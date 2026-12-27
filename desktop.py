"""Local-only Compose and process lifecycle."""

import msvcrt
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import psycopg2

root = Path(sys.prefix).parent
url = "http://127.0.0.1:8000"
http = build_opener(ProxyHandler({}))


def configure(env):
    password = root / "db-password"
    if not password.exists():
        with password.open("x") as f:
            f.write(secrets.token_hex(32))
    env.update(
        POSTGRES_USER="dropread_dev",
        POSTGRES_DB="dropread_dev",
        POSTGRES_PORT="55433",
        POSTGRES_PASSWORD=password.read_text().strip(),
        DROPREAD_LOCAL="fixtures",
        NO_PROXY="127.0.0.1,localhost",
    )
    docker = (
        Path.home() / "AppData/Local/Programs/DockerDesktop/resources/bin/docker.exe"
    )
    return [
        str(docker) if docker.exists() else "docker",
        "--context",
        "desktop-linux",
        "compose",
        "--env-file",
        "NUL",
        "-f",
        "compose.dev.yaml",
        "-p",
        "dropread-local",
    ]


def running(name):
    with (root / (name + ".lock")).open("ab") as handle:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        return False


def ready():
    try:
        with http.open(url + "/ready", timeout=1) as r:
            return r.read() == b'{"dropread":"fixtures"}'
    except OSError:
        return False


def manage(command, env):
    compose = configure(env)

    def run(*args):
        subprocess.run(args, env=env, check=True)

    if command == "doctor":
        import redis

        try:
            print(
                "Redis loopback:",
                redis.Redis(
                    host="127.0.0.1", port=56379, socket_connect_timeout=0.3
                ).ping(),
            )
        except redis.RedisError:
            print("Optional Redis unavailable. PostgreSQL remains authoritative.")
        print("Monitoring requested:", (root / "monitor.enabled").exists())
        run(*compose, "ps")
        print("API 127.0.0.1:8000 ready:", ready(), "worker lock:", running("worker"))
        try:
            with (
                psycopg2.connect(
                    host="127.0.0.1",
                    port=55433,
                    user="dropread_dev",
                    password=env["POSTGRES_PASSWORD"],
                    dbname="dropread_dev",
                    connect_timeout=2,
                ) as conn,
                conn.cursor() as cur,
            ):
                cur.execute(
                    "SELECT current_database(),extversion FROM pg_extension WHERE extname='vector'"
                )
                print("DB 127.0.0.1:55433 and pgvector:", cur.fetchone())
        except psycopg2.Error:
            print("Development database unavailable")
        return
    if command == "logs":
        for name in ("api", "worker"):
            path = root / (name + ".log")
            if path.exists():
                for line in path.read_text(errors="replace").splitlines()[-25:]:
                    print(line.replace(env["POSTGRES_PASSWORD"], "[redacted]"))
        return
    if command in ("restart", "down"):
        for name in ("api", "worker"):
            (root / (name + ".stop")).touch()
        for _ in range(100):
            if not any(running(n) for n in ("api", "worker")):
                break
            time.sleep(0.1)
        else:
            raise SystemExit("Shutdown timed out. Check dev logs.")
        run(*compose, "stop", "db")
        if command == "down":
            return
    run(*compose, "up", "-d", "--wait", "--wait-timeout", "90", "db")
    with psycopg2.connect(
        host="127.0.0.1",
        port=55433,
        user="dropread_dev",
        password=env["POSTGRES_PASSWORD"],
        dbname="dropread_dev",
        connect_timeout=4,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select current_database(),current_user,exists(select from pg_available_extensions where name='vector')"
            )
            if cur.fetchone() != ("dropread_dev", "dropread_dev", True):
                raise SystemExit("Invalid development database")
    run(sys.executable, "-m", "alembic", "upgrade", "head")
    run(sys.executable, "-m", "briefing", "init")
    if command == "setup":
        return
    for name in ("worker", "api"):
        if running(name):
            continue
        (root / (name + ".stop")).unlink(missing_ok=True)
        with (root / (name + ".log")).open("ab") as log:
            subprocess.Popen(
                [sys.executable, "-u", "-m", "briefing", name],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
    for _ in range(90):
        if ready():
            print(url)
            if command == "demo":
                os.startfile(url)
            return
        time.sleep(0.4)
    raise SystemExit("Readiness timeout. Check dev logs.")
