import msvcrt
import sys
import time
from pathlib import Path

import psycopg2

from briefing import jobs

root = Path(sys.prefix).parent


def main(name):
    if name == "init":
        jobs.start()
        jobs.init()
        return
    marker = root / (name + ".running")
    stop = root / (name + ".stop")
    with (root / (name + ".lock")).open("ab") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        marker.touch()
        try:
            if name == "api":
                from briefing.reload import supervise

                supervise(stop)
            elif name == "worker":
                jobs.start()
                while not stop.exists():
                    try:
                        jobs.tick()
                    except (psycopg2.OperationalError, psycopg2.InterfaceError):
                        print("Local database unavailable. Reconnecting.")
                        jobs.POOL.closeall()
                        while not stop.exists():
                            time.sleep(1)
                            try:
                                jobs.start()
                                break
                            except psycopg2.OperationalError:
                                continue
                    time.sleep(0.35)
        finally:
            marker.unlink(missing_ok=True)
            if name == "worker" and jobs.POOL is not None:
                jobs.POOL.closeall()


if __name__ == "__main__":
    main(sys.argv[1])
