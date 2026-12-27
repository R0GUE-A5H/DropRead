"""Restart only the offline API child, preserving the launcher's Windows lock."""

import asyncio
import hashlib
import multiprocessing
from pathlib import Path


def fingerprint(directory):
    return tuple(
        (path.name, hashlib.sha256(path.read_bytes()).digest())
        for path in sorted(directory.glob("*.py"))
    )


async def serve(stop):
    import uvicorn

    from briefing.web import app

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=8000,
            access_log=False,
            proxy_headers=False,
            timeout_graceful_shutdown=3,
        )
    )
    parent = multiprocessing.parent_process()
    task = asyncio.create_task(server.serve())
    while not task.done() and not stop.is_set() and parent.is_alive():
        await asyncio.sleep(0.2)
    server.should_exit = True
    await task


def child(stop):
    from briefing import jobs

    jobs.start()
    try:
        asyncio.run(serve(stop))
    finally:
        jobs.POOL.closeall()


def supervise(stop):
    import time

    context = multiprocessing.get_context("spawn")
    directory = Path(__file__).parent
    while not stop.exists():
        try:
            version = fingerprint(directory)
        except OSError:
            time.sleep(0.5)
            continue
        shutdown = context.Event()
        process = context.Process(target=child, args=(shutdown,))
        process.start()
        try:
            while not stop.exists():
                time.sleep(0.5)
                if not process.is_alive():
                    raise SystemExit("Fixture API exited. Check dev logs.")
                try:
                    updated = fingerprint(directory)
                    if updated == version:
                        continue
                    for filename, _ in updated:
                        compile((directory / filename).read_bytes(), filename, "exec")
                except SyntaxError:
                    print("Invalid Python edit. Keeping the running fixture API.")
                    version = updated
                    continue
                except OSError:
                    continue
                print("Fixture source changed. Reloading API.")
                break
        finally:
            shutdown.set()
            process.join(6)
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()
