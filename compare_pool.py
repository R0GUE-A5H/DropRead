"""Fixture-only ABBA replay on a separate listener. Requires dev up and dev redis."""

import json
import os
import statistics
import subprocess
import sys
import time
import uuid
from pathlib import Path
from threading import BoundedSemaphore

import desktop
from briefing import jobs
from src.ai_newsletter.services import accelerator


def server(size):
    import uvicorn
    from psycopg2.pool import ThreadedConnectionPool

    from briefing import web

    jobs.slots = BoundedSemaphore(size)
    jobs.ThreadedConnectionPool = lambda low, high, **kw: ThreadedConnectionPool(
        low, size, **kw
    )
    jobs.start()
    scope = str(uuid.uuid4())
    limited = accelerator.limited
    accelerator.limited = lambda _: limited(scope)
    uvicorn.run(
        web.app, host="127.0.0.1", port=18000, access_log=False, log_level="error"
    )


def run():
    from urllib.request import Request

    from psutil import Process

    import measurement
    from measurement import bench

    desktop.url = "http://127.0.0.1:18000"

    def request(*args, **kwargs):
        req = Request(*args, **kwargs)
        if req.has_header("Origin"):
            req.add_header("Origin", "http://127.0.0.1:8000")
        return req

    measurement.Request = request
    assert not desktop.ready()
    results = []
    for size in (12, 4, 4, 12):
        proc = subprocess.Popen(
            [sys.executable, __file__, str(size)],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError("Listener failed")
                if desktop.ready():
                    break
                time.sleep(0.2)
            assert proc.poll() is None and desktop.ready()
            row = bench(port=18000)
            row.update(pool=size)
            for batch in row["rows"]:
                batch["p99_ms"] = max(batch["samples_ms"], default=None)
            results.append(row)
            print(
                size,
                statistics.median(
                    b["p95_ms"]
                    for b in row["rows"]
                    if b["concurrency"] == 50 and b["p95_ms"] is not None
                ),
                flush=True,
            )
        finally:
            children = Process(proc.pid).children() if proc.poll() is None else []
            for child in children:
                child.terminate()
            proc.terminate()
            proc.wait(timeout=10)
    Path("docs/pool-replay.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    desktop.configure(os.environ)
    jobs.guard(os.environ)
    if len(sys.argv) > 1:
        server(int(sys.argv[1]))
    else:
        run()
