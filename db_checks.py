"""Only invoked against a freshly created test cluster."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg2

from briefing import jobs
from coverage_local import command


def crash_pair():
    ids = {
        jobs.submit(jobs.USER, str(uuid4()), topic, False)
        for topic in ("crash one", "crash two")
    }
    children = [
        subprocess.Popen(
            [*command(os.environ, "children"), __file__, "crash"],
            stdout=subprocess.PIPE,
            stdin=subprocess.PIPE,
            text=True,
        )
        for _ in ids
    ]
    try:
        claimed = {p.stdout.readline().strip() for p in children}
        assert claimed == ids
    finally:
        for child in children:
            child.kill()
        for child in children:
            child.wait(timeout=10)
    with jobs.db() as c:
        c.execute(
            "UPDATE demo.jobs SET available=now() WHERE state='running' AND id::text=ANY(%s)",
            (list(ids),),
        )
        assert c.rowcount == 2
    for _ in ids:
        item = jobs.claim()
        assert item[0] in ids and item[3] == 2
        assert jobs.finish(item, "recovered") and not jobs.finish(item, "duplicate")
    try:
        with jobs.db() as victim:
            victim.execute("SELECT pg_backend_pid()")
            with jobs.db() as control:
                control.execute("SELECT pg_terminate_backend(%s)", victim.fetchone())
                assert control.fetchone()[0]
            victim.execute("SELECT pg_sleep(1)")
    except (psycopg2.InterfaceError, psycopg2.OperationalError):
        pass
    else:
        raise AssertionError("Connection interruption not observed")
    with jobs.db() as c:
        c.execute("SELECT 1")
        assert c.fetchone() == (1,)
    print(
        "PASS: two crashed processes, lease recovery, backend disconnect and reconnect"
    )


def check():
    if os.environ["POSTGRES_DB"] != "dropread_test":
        raise RuntimeError("Disposable test DB required")
    jobs.start()
    jobs.init()
    if sys.argv[1:] == ["crash"]:
        print(jobs.claim()[0], flush=True)
        sys.stdin.readline()
        return
    with ThreadPoolExecutor(4) as initializers:
        list(initializers.map(lambda _: jobs.init(), range(8)))
    print("PASS: concurrent schema initialization")
    crash_pair()
    user = jobs.USER
    key = str(uuid4())

    def request(_):
        return jobs.submit(user, key, "Python", False)

    with ThreadPoolExecutor(2) as workers:
        ids = list(workers.map(request, range(2)))
        assert len(set(ids)) == 1
        assert jobs.submit(user, str(uuid4()), "Python", False) == ids[0]
        try:
            jobs.submit(user, key, "Solar", False)
        except ValueError:
            pass
        else:
            raise AssertionError("Key conflict accepted")
        claims = list(workers.map(lambda _: jobs.claim(), range(2)))
        assert claims.count(None) == 1
        old = next(filter(bool, claims))
        with jobs.db() as c:
            c.execute("UPDATE demo.jobs SET available=now() WHERE id=%s", (old[0],))
        new = jobs.claim()
        assert not jobs.finish(old, "stale")
        assert jobs.finish(new, "current")
        with jobs.db() as c:
            c.execute(
                "INSERT INTO demo.subscriptions VALUES(%s,now(),'UTC')", (new[0],)
            )

        def schedule(_):
            with jobs.db() as c:
                jobs.schedule(c)

        list(workers.map(schedule, range(2)))
        scheduled = jobs.claim()
        assert scheduled and not jobs.claim()
        assert jobs.finish(scheduled, "source")
        assert not jobs.finish(scheduled, "duplicate")
        jobs.tick()
        with jobs.db() as c:
            c.execute(
                "SELECT recipient,body FROM demo.outbox WHERE captured IS NOT NULL"
            )
            assert c.fetchall() == [("reader@example.invalid", "source")]
            other = str(uuid4())
            c.execute(
                "INSERT INTO users(id,email,name) VALUES(%s,'other@example.invalid','Other')",
                (other,),
            )
        assert jobs.submit(other, key, "Python", False) != ids[0]
    assert jobs.transition(other, str(jobs_id := jobs.claim()[0]), "cancel")
    assert not jobs.transition(user, jobs_id, "retry")
    terminal = jobs.submit(user, str(uuid4()), "fail", False)
    for _ in range(3):
        entry = jobs.claim()
        assert jobs.renew(entry)
        assert jobs.finish(entry, None)
        with jobs.db() as c:
            c.execute("UPDATE demo.jobs SET available=now() WHERE id=%s", (terminal,))
    assert not jobs.claim()
    assert jobs.transition(user, terminal, "retry")
    current = jobs.claim()
    assert current[3] == 1
    assert jobs.transition(user, terminal, "cancel")
    assert not jobs.renew(current) and not jobs.finish(current, "late")
    plans = {}
    with jobs.db() as c:
        c.execute("SET LOCAL statement_timeout=60000")
        c.execute("SELECT setseed(0.42)")
        c.execute("""INSERT INTO digest_cache(id,topic,content,topic_embedding)
           SELECT gen_random_uuid(),i::text,'fixture',array(select random()+i*0 from generate_series(1,384))::vector
           FROM generate_series(1,1000) AS i""")
        c.execute("ANALYZE digest_cache")
        c.execute("SELECT topic_embedding::text FROM digest_cache WHERE topic='1'")
        query = c.fetchone()[0]
        sql = "SELECT topic FROM digest_cache ORDER BY topic_embedding <=> %s::vector LIMIT 10"
        c.execute("SET LOCAL enable_indexscan=off")
        c.execute(sql, (query,))
        exact = set(c.fetchall())
        c.execute("SET LOCAL enable_indexscan=on")
        c.execute(sql, (query,))
        c.execute("SET LOCAL enable_seqscan=off")
        c.execute(sql, (query,))
        plans["recall10"] = len(exact.intersection(c.fetchall())) / 10
        c.execute("SELECT pg_relation_size('digest_cache_embedding_idx')")
        plans["hnsw_bytes"] = c.fetchone()[0]
        for label, stmt, params in [
            ("vector", sql, (query,)),
            (
                "claim",
                "SELECT id FROM demo.jobs WHERE state IN ('queued','running') AND available<=now() ORDER BY available LIMIT 1 FOR UPDATE SKIP LOCKED",
                (),
            ),
        ]:
            if label == "claim":
                c.execute("SET LOCAL enable_seqscan=on")
            c.execute("EXPLAIN (ANALYZE, BUFFERS) " + stmt, params)
            plans[label] = [
                line.replace(query, "<fixture vector>") for (line,) in c.fetchall()
            ]
    import json
    from pathlib import Path

    Path("docs/replay-plans.json").write_text(json.dumps(plans, indent=2))
    jobs.POOL.closeall()
    print(
        "PASS: scoped keys, singleflight, competing claims, fencing, due slot and outbox"
    )


if __name__ == "__main__":
    check()
