"""Postgres-backed fixture jobs. Each cursor scope commits or rolls back."""

import os
import time
from contextlib import contextmanager
from datetime import UTC, timedelta
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg2.pool import ThreadedConnectionPool

from src.ai_newsletter.utils import telemetry

USER = "00000000-0000-4000-8000-000000000001"
POOL = None
# Keep the concurrency cap aligned with retained warm connections.
slots = BoundedSemaphore(4)


def guard(env):
    if any(env.get(k) for k in ("PGSERVICE", "PGHOSTADDR", "PGOPTIONS")):
        raise RuntimeError("Conflicting PostgreSQL configuration")
    target = tuple(
        env.get(k)
        for k in ("POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_USER", "POSTGRES_DB")
    )
    if (
        target
        not in [
            ("127.0.0.1", "55433", "dropread_dev", "dropread_dev"),
            ("127.0.0.1", "55432", "dropread_test", "dropread_test"),
        ]
        or env.get("APP_ENV") != "offline"
        or env.get("DROPREAD_LOCAL") != "fixtures"
        or env.get("DATABASE_URL")
    ):
        raise RuntimeError("Offline mode requires isolated local settings")


def start():
    global POOL
    guard(os.environ)
    POOL = ThreadedConnectionPool(
        4,
        4,
        host="127.0.0.1",
        port=os.environ["POSTGRES_PORT"],
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=3,
        options="-c statement_timeout=4000 -c timezone=UTC",
    )


@contextmanager
def db():
    start = time.perf_counter()
    if not slots.acquire(timeout=5):
        raise TimeoutError("Database busy")
    try:
        conn = POOL.getconn()
        try:
            with conn, conn.cursor() as cur:
                telemetry.duration("pool", time.perf_counter() - start)
                yield cur
        finally:
            POOL.putconn(conn, close=bool(conn.closed))
    finally:
        slots.release()


def init():
    with db() as c:
        # Concurrent initializers otherwise race to upgrade table locks for ALTER.
        c.execute("SELECT pg_advisory_xact_lock(17482, 1)")
        c.execute(Path(__file__).with_name("schema.sql").read_text())
        c.execute(
            "INSERT INTO users(id,email,name) VALUES(%s,'reader@example.invalid','Local reader') ON CONFLICT(id) DO NOTHING",
            (USER,),
        )


def create(c, owner, topic, fail=False, sub=None, slot=None):
    job = str(uuid4())
    c.execute(
        "INSERT INTO digests(id,user_id,title,content,status,current_step) VALUES(%s,%s,%s,'','running','Queued')",
        (job, owner, topic),
    )
    c.execute(
        "INSERT INTO demo.jobs(id,owner,topic,fail_once,subscription,slot) VALUES(%s,%s,%s,%s,%s,%s)",
        (job, owner, topic, fail, sub, slot),
    )
    if parent := telemetry.carrier():
        c.execute("UPDATE demo.jobs SET traceparent=%s WHERE id=%s", (parent, job))
    return job


def submit(owner, key, topic, fail):
    payload = f"{fail}:{topic}"
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (owner,))
        c.execute(
            "SELECT payload,job FROM demo.requests WHERE owner=%s AND key=%s",
            (owner, key),
        )
        if row := c.fetchone():
            if row[0] != payload:
                raise ValueError("Key reused with different input")
            return row[1]
        c.execute(
            "SELECT id FROM demo.jobs WHERE owner=%s AND topic=%s AND fail_once=%s AND subscription IS NULL AND state IN ('queued','running') LIMIT 1",
            (owner, topic, fail),
        )
        row = c.fetchone()
        job = row[0] if row else create(c, owner, topic, fail)
        c.execute(
            "INSERT INTO demo.requests VALUES(%s,%s,%s,%s)", (owner, key, payload, job)
        )
        return job


def following(slot, zone):
    # First fold in autumn. A nonexistent spring time shifts forward by the gap.
    return (slot.astimezone(ZoneInfo(zone)) + timedelta(days=7)).astimezone(UTC)


def schedule(c):
    c.execute("""SELECT s.job,s.due,s.zone,j.owner,j.topic FROM demo.subscriptions s JOIN demo.jobs j ON j.id=s.job
     WHERE due<=now() ORDER BY due LIMIT 1 FOR UPDATE OF s SKIP LOCKED""")
    if row := c.fetchone():
        sub, slot, zone, owner, topic = row
        create(c, owner, topic, sub=sub, slot=slot)
        c.execute(
            "UPDATE demo.subscriptions SET due=%s WHERE job=%s",
            (following(slot, zone), sub),
        )


def claim():
    with db() as c:
        c.execute(
            """UPDATE demo.jobs SET state='failed' WHERE tries>=3 AND state='running' AND available<=now() RETURNING id"""
        )
        for (job,) in c.fetchall():
            c.execute(
                "UPDATE digests SET status='failed',current_step='Lease expired' WHERE id=%s",
                (job,),
            )
        c.execute("""UPDATE demo.jobs SET state='running',tries=tries+1,token=gen_random_uuid(),available=now()+interval '15 seconds'
          WHERE id=(SELECT id FROM demo.jobs WHERE state IN ('queued','running') AND available<=now()
          ORDER BY available LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id,token,topic,tries,fail_once""")
        return c.fetchone()


def finish(item, body):
    job, token, _, tries, _ = item
    state = "ready" if body else ("failed" if tries >= 3 else "queued")
    with db() as c:
        c.execute(
            """UPDATE demo.jobs SET state=%s,available=now()+(power(2,tries)+random())*interval '1 second'
          WHERE id=%s AND token=%s AND state='running' AND available>now() RETURNING subscription""",
            (state, job, token),
        )
        row = c.fetchone()
        if not row:
            return False
        c.execute(
            "UPDATE digests SET content=%s,status=%s,current_step=%s WHERE id=%s",
            (
                body or "",
                "running" if state == "queued" else state,
                "Retry scheduled" if state == "queued" else state,
                job,
            ),
        )
        if body and row[0]:
            c.execute(
                "INSERT INTO demo.outbox(job,recipient,body) SELECT %s,email,%s FROM users JOIN digests ON digests.user_id=users.id WHERE digests.id=%s",
                (job, body, job),
            )
        return True


def renew(item):
    with db() as c:
        c.execute(
            """UPDATE demo.jobs SET available=now()+interval '15 seconds'
            WHERE id=%s AND token=%s AND state='running' AND available>now()""",
            item[:2],
        )
        return c.rowcount == 1


def transition(owner, job, action):
    target, allowed = (
        ("cancelled", ["queued", "running"])
        if action == "cancel"
        else ("queued", ["failed"])
    )
    with db() as c:
        c.execute(
            """UPDATE demo.jobs SET state=%s,tries=0,token=NULL,available=now()
            WHERE id=%s AND owner=%s AND state=ANY(%s)""",
            (target, job, owner, allowed),
        )
        if not c.rowcount:
            return False
        c.execute(
            "UPDATE digests SET status=%s,current_step=%s WHERE id=%s",
            ("failed" if action == "cancel" else "running", target, job),
        )
        return True


def execute(item, render):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    job, _, topic, tries, fail = item
    start = monotonic()
    with ThreadPoolExecutor(1) as executor:
        future = executor.submit(render, topic)
        while True:
            try:
                body = future.result(timeout=3)
                break
            except TimeoutError:
                if future.done():
                    body = None
                    break
                if not renew(item):
                    return
            except Exception:
                body = None
                break
    if fail and tries == 1:
        body = None
    published = finish(item, body)
    print(
        json.dumps(
            dict(
                job=job,
                attempt=tries,
                generated=bool(body),
                committed=published,
                ms=round(1000 * (monotonic() - start), 2),
            )
        )
    )


def tick():
    with db() as c:
        c.execute(
            "INSERT INTO demo.heartbeat VALUES(1,now()) ON CONFLICT(id) DO UPDATE SET seen=now()"
        )
        schedule(c)
        c.execute("UPDATE demo.outbox SET captured=now() WHERE captured IS NULL")
        if telemetry.enabled():
            c.execute("""SELECT count(*) FILTER(WHERE state='queued'),
                coalesce(max(extract(epoch from now()-available)) FILTER(WHERE state='queued' AND available<now()),0),
                coalesce(sum(greatest(tries-1,0)),0),count(*) FILTER(WHERE state='failed'),
                (SELECT count(*) FROM demo.outbox WHERE captured IS NULL) FROM demo.jobs""")
            for name, value in zip(
                ("queue", "age", "retries", "failed", "outbox"),
                c.fetchone(),
                strict=True,
            ):
                telemetry.gauge(name, value)
            for name in ("tokens", "cost", "busy"):
                telemetry.gauge(name, 0)
    if item := claim():
        from briefing.accelerator import cached
        from briefing.sources import render

        with db() as c:
            c.execute("SELECT owner,traceparent FROM demo.jobs WHERE id=%s", (item[0],))
            row = c.fetchone()
        if not row:
            return
        owner, parent = row
        start = time.perf_counter()
        telemetry.gauge("busy", 1)
        try:
            with telemetry.span("fixture.render", parent):
                execute(item, lambda topic: cached(str(owner), topic, render))
        finally:
            telemetry.duration("render", time.perf_counter() - start)
            telemetry.gauge("busy", 0)
