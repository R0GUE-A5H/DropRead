"""Offline submission benchmark with isolated pool/SQL instrumentation."""

import json
import os
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier

import psutil

from briefing import jobs
from desktop import configure
from measurement import bench


def run():
    configure(os.environ)
    jobs.start()
    spans = {k: [] for k in ["pool", "lock", "lookup", "other"]}
    acquire = jobs.db

    @contextmanager
    def measured():
        start = time.perf_counter()
        with acquire() as c:
            spans["pool"].append(time.perf_counter() - start)

            class Cursor:
                fetchone = c.fetchone

                def execute(self, sql, args):
                    t = time.perf_counter()
                    c.execute(sql, args)
                    k = (
                        "lock"
                        if "advisory" in sql
                        else "lookup"
                        if "SELECT payload" in sql
                        else "other"
                    )
                    spans[k].append(time.perf_counter() - t)

            yield Cursor()

    key = str(uuid.uuid4())
    barrier = Barrier(50)

    def submit(_):
        barrier.wait()
        return jobs.submit(jobs.USER, key, "Python asyncio", False)

    jobs.db = measured
    try:
        with ThreadPoolExecutor(50) as pool:
            assert len(set(pool.map(submit, range(50)))) == 1
    finally:
        jobs.db = acquire
        jobs.POOL.closeall()
    api = psutil.Process(
        next(
            c.pid
            for c in psutil.net_connections(kind="tcp4")
            if c.status == "LISTEN" and c.laddr == ("127.0.0.1", 8000)
        )
    )

    def cpu():
        t = api.cpu_times()
        return t.user + t.system

    initial = cpu()
    result = bench()
    result["api_cpu_seconds"] = cpu() - initial
    result["profile_ms"] = {
        k: [1000 * x for x in values] for k, values in spans.items()
    }
    for row in result["rows"]:
        row["p99_ms"] = max(row["samples_ms"])
    Path("docs", sys.argv[1] + ".json").write_text(json.dumps(result, indent=2))
    print(
        {
            k: (len(v), round(statistics.median(v), 2))
            for k, v in result["profile_ms"].items()
            if v
        }
    )
    print([round(r["p95_ms"], 2) for r in result["rows"] if r["concurrency"] == 50])


if __name__ == "__main__":
    run()
