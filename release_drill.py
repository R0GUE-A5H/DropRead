"""Single-host validation only. Start fresh loopback containers, never restart the development stack."""

import json
import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psutil
import psycopg2
import redis

from briefing import jobs
from src.ai_newsletter.services import accelerator

clock = time.monotonic


def cache():
    accelerator.client = redis.Redis(
        host="127.0.0.1",
        port=56380,
        decode_responses=True,
        socket_timeout=0.25,
        socket_connect_timeout=0.2,
        retry=accelerator.Retry(accelerator.NoBackoff(), 0),
    )


def worker():
    jobs.start()
    cache()
    while True:
        jobs.tick()
        time.sleep(0.04)


def drill(env):
    from desktop import configure

    docker = configure({})[:3]
    env.update(
        DROPREAD_LOCAL="fixtures",
        POSTGRES_DB="dropread_test",
        POSTGRES_USER="dropread_test",
        POSTGRES_PORT="55432",
        POSTGRES_PASSWORD=secrets.token_hex(24),
    )
    jobs.guard(env)
    containers = []
    children = []
    results = {}

    def cli(*args):
        return subprocess.check_output(
            [*docker, *args], env=env, text=True, timeout=90
        ).strip()

    def start(image, port, *flags):
        cid = cli("run", "--pull=never", "-d", "-p", "127.0.0.1:" + port, *flags, image)
        containers.append(cid)
        return cid

    def run(*args):
        subprocess.run([sys.executable, *args], env=env, check=True, timeout=240)

    def wait(probe, limit=60):
        t = clock()
        failures = 0
        while clock() - t < limit:
            try:
                if probe():
                    return dict(seconds=round(clock() - t, 3), failed_probes=failures)
            except (psycopg2.Error, redis.RedisError, OSError):
                pass
            failures += 1
            time.sleep(0.2)
        raise TimeoutError("Local probe failed")

    def query(sql):
        with jobs.db() as cur:
            cur.execute(sql)
            return cur.fetchone()[0]

    try:
        pg = start(
            "pgvector/pgvector:pg18",
            "55432:5432",
            "-e",
            "POSTGRES_USER",
            "-e",
            "POSTGRES_PASSWORD",
            "-e",
            "POSTGRES_DB",
        )
        rc = start("redis:7.4-alpine", "56380:6379")
        os.environ.update(env)
        cache()
        wait(accelerator.client.ping)
        wait(
            lambda: (
                psycopg2.connect(
                    host="127.0.0.1",
                    dbname="dropread_test",
                    port=55432,
                    user="dropread_test",
                    password=env["POSTGRES_PASSWORD"],
                    connect_timeout=2,
                ).close()
                is None
            )
        )
        for action, rev in [
            ("upgrade", "head"),
            ("downgrade", "-1"),
            ("upgrade", "head"),
        ]:
            run("-m", "alembic", action, rev)
        run("-m", "alembic", "check")
        run("application_bench.py", "--smoke")
        run("db_checks.py")
        jobs.start()
        jobs.init()
        pending = "SELECT count(*) FROM demo.jobs WHERE state IN ('queued','running')"
        assert query(pending) == 0
        item_id = jobs.submit(jobs.USER, str(uuid4()), "delayed source", False)
        old = jobs.claim()
        assert old[0] == item_id
        began = clock()
        time.sleep(15.2)
        replacement = jobs.claim()
        assert (
            replacement[0] == item_id
            and not jobs.finish(old, "late")
            and jobs.finish(replacement, "current")
        )
        results["natural_lease_reclaim_seconds"] = round(clock() - began, 3)
        started = clock()
        cli("restart", "-t", "2", pg)
        probe = wait(lambda: query("SELECT 1") == 1)
        results["postgres"] = {
            **probe,
            "restart_to_success": round(clock() - started, 3),
        }
        from briefing.accelerator import cached

        replacement_key = uuid4().hex
        cli("stop", "-t", "1", rc)
        t = clock()
        assert cached(replacement_key, "outage", lambda _: "fallback") == "fallback"
        results["redis_fallback_seconds"] = round(clock() - t, 3)
        t = clock()
        cli("start", rc)
        wait(accelerator.client.ping)
        assert cached(replacement_key, "outage", lambda _: "restored") == "restored"
        assert cached(replacement_key, "outage", lambda _: "unexpected") == "restored"
        results["redis_restart_to_hit_seconds"] = round(clock() - t, 3)
        for _ in range(2):
            children.append(
                subprocess.Popen([sys.executable, __file__, "worker"], env=env)
            )

        # Windows venv launchers may spawn a second interpreter. Sample
        # the entire tree so the wrapper cannot hide the worker cost.
        def worker_tree():
            roots = [psutil.Process(c.pid) for c in children]
            return roots + [p for root in roots for p in root.children(recursive=True)]

        before = query("SELECT count(*) FROM demo.jobs WHERE state='ready'")
        samples = []
        errors = 0
        start_time = clock()
        with ThreadPoolExecutor(4) as clients:
            for batch in range(60):
                key = str(uuid4())
                futures = [
                    clients.submit(jobs.submit, jobs.USER, key, f"solar {batch}", False)
                    for _ in range(4)
                ]
                ids = set()
                for future in futures:
                    try:
                        ids.add(future.result(timeout=10))
                    except (TimeoutError, psycopg2.Error):
                        errors += 1
                assert len(ids) == 1
                samples.append(
                    dict(
                        seconds=round(clock() - start_time, 3),
                        depth=query(pending),
                        worker_rss=sum(p.memory_info().rss for p in worker_tree()),
                    )
                )
                time.sleep(0.5)
        results["drain"] = wait(lambda: query(pending) == 0, 120)
        done = query("SELECT count(*) FROM demo.jobs WHERE state='ready'") - before
        results.update(
            requests=240,
            errors=errors,
            ready=done,
            seconds=round(clock() - start_time, 3),
            workers=2,
            samples=samples,
            peak_depth=max(s["depth"] for s in samples),
            peak_worker_rss=max(s["worker_rss"] for s in samples),
            process_tree_cpu_seconds=[
                round(p.cpu_times().user + p.cpu_times().system, 3)
                for p in worker_tree()
            ],
        )
        assert done == 60 and not errors

        def pgcmd(*args):
            return cli("exec", pg, *args)

        pgcmd(
            "pg_dump",
            "-U",
            "dropread_test",
            "-Fc",
            "-f",
            "/tmp/check.dump",
            "dropread_test",
        )
        pgcmd("createdb", "-U", "dropread_test", "restored")
        pgcmd(
            "pg_restore",
            "-U",
            "dropread_test",
            "--exit-on-error",
            "-d",
            "restored",
            "/tmp/check.dump",
        )
        sql = "SELECT count(*) FROM demo.jobs WHERE state='ready'"
        assert int(
            pgcmd("psql", "-U", "dropread_test", "-d", "restored", "-Atc", sql)
        ) == query(sql)
        results["restore_verified"] = True
        Path("docs/release-drill.json").write_text(json.dumps(results, indent=2))
        print({k: v for k, v in results.items() if k != "samples"})
    finally:
        for child in children:
            if child.poll() is None:
                for proc in psutil.Process(child.pid).children(recursive=True):
                    proc.terminate()
                child.terminate()
            child.wait(timeout=10)
        for cid in containers:
            cli("rm", "-f", "-v", cid)


if __name__ == "__main__":
    if sys.argv[1:] != ["worker"]:
        raise SystemExit("Use dev release-drill")
    worker()
