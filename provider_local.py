"""Windows launcher for the original app. No fixture identity, no scheduled sends."""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import psycopg2

ROOT = Path(sys.prefix).parent
URL = "http://localhost:8080"
TARGET = dict(
    APP_ENV="desktop",
    POSTGRES_HOST="127.0.0.1",
    POSTGRES_PORT="55433",
    POSTGRES_USER="dropread_dev",
    POSTGRES_DB="dropread_app",
)
FIELDS = "GROQ_API_KEY RESEND_API_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET NEWSAPI_KEY".split()


def check_target(env):
    if any(env.get(k) != v for k, v in TARGET.items()) or any(
        env.get(k)
        for k in (
            "PGHOSTADDR",
            "PGSERVICE",
            "DATABASE_URL",
            "DROPREAD_LOCAL",
            "PGOPTIONS",
        )
    ):
        raise RuntimeError("Unexpected local settings")


def keys(env):
    if not (ROOT / "providers.dpapi").exists():
        return {}
    raw = subprocess.check_output(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            "provider_keys.ps1",
            str(ROOT),
            "-Read",
        ],
        env=env,
        stderr=subprocess.DEVNULL,
    )
    data = json.loads(raw)
    if set(data) != set(FIELDS) or not all(data.values()):
        raise RuntimeError("Incomplete credential bundle")
    return data


def stop():
    from desktop import running

    (ROOT / "original.stop").touch()
    for _ in range(120):
        if not running("original"):
            return
        time.sleep(0.2)
    raise SystemExit("Original app shutdown timed out")


def launch(env):
    from desktop import configure

    compose = configure(env)
    subprocess.run([*compose, "up", "-d", "--wait", "db"], env=env, check=True)
    conn = psycopg2.connect(
        host="127.0.0.1",
        port=55433,
        user="dropread_dev",
        dbname="dropread_dev",
        password=env["POSTGRES_PASSWORD"],
        connect_timeout=4,
    )
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname='dropread_app'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE dropread_app")
    conn.close()
    env.pop("DROPREAD_LOCAL", None)
    env.update(TARGET)
    check_target(env)
    secret = ROOT / "original-session"
    if not secret.exists():
        with secret.open("x") as f:
            f.write(secrets.token_urlsafe(64))
    env.update(
        SECRET_KEY=secret.read_text().strip(),
        APP_URL=URL,
        ALLOWED_ORIGINS=URL,
        SERPER_API_KEY="",
        LANGFUSE_BASE_URL="https://jp.cloud.langfuse.com",
    )
    for k in FIELDS:
        env[k] = ""
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True
    )
    stop()
    (ROOT / "original.stop").unlink(missing_ok=True)
    output = (
        os.devnull if (ROOT / "providers.dpapi").exists() else ROOT / "original.log"
    )
    with open(output, "wb") as log:
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "provider_local"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    http = build_opener(ProxyHandler({}))
    for _ in range(180):
        if proc.poll() is not None:
            raise SystemExit("Original app failed to start. See private original.log")
        try:
            with http.open("http://127.0.0.1:8080/local/ready", timeout=1) as res:
                result = json.load(res)
                if result["app"] == "DropRead original":
                    print(URL, "settings loaded:", result["configured"])
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit("Readiness timeout")


def verify(env):
    import httpx

    data = keys(env)
    if not data:
        raise SystemExit("No local keys saved. Run dev keys first.")
    probes = {
        "Groq": (
            "https://api.groq.com/openai/v1/models",
            {"headers": {"Authorization": "Bearer " + data["GROQ_API_KEY"]}},
        ),
        "Resend": (
            "https://api.resend.com/domains",
            {"headers": {"Authorization": "Bearer " + data["RESEND_API_KEY"]}},
        ),
        "NewsAPI": (
            "https://newsapi.org/v2/top-headlines/sources",
            {"headers": {"X-Api-Key": data["NEWSAPI_KEY"]}},
        ),
        "Langfuse": (
            "https://jp.cloud.langfuse.com/api/public/projects",
            {"auth": (data["LANGFUSE_PUBLIC_KEY"], data["LANGFUSE_SECRET_KEY"])},
        ),
    }
    statuses = {}
    with httpx.Client(timeout=8, trust_env=False, follow_redirects=False) as client:
        for name, (url, options) in probes.items():
            try:
                response = client.get(url, **options)
                statuses[name] = response.status_code
                if response.status_code == 200 and "json" not in response.headers.get(
                    "content-type", ""
                ):
                    statuses[name] = "Unexpected response format"
            except (httpx.HTTPError, ValueError, UnicodeError):
                statuses[name] = "Request failed"
    statuses["Google"] = "Sign in via localhost to test the callback"
    (ROOT / "provider-status.json").write_text(json.dumps(statuses))
    print(json.dumps(statuses, indent=2))
    return all(statuses[name] == 200 for name in probes)


def command(verb, env):
    if verb == "providers":
        raise SystemExit(0 if verify(env) else 1)
    if verb == "original-stop":
        return stop()
    if verb == "keys":
        if subprocess.call(
            [
                "powershell.exe",
                "-NoProfile",
                "-STA",
                "-File",
                "provider_keys.ps1",
                str(ROOT),
            ],
            env=env,
        ):
            raise SystemExit("Key entry cancelled or unavailable")
        verify(env)
        launch(env)
        os.startfile(URL + "/local/providers")
    else:
        launch(env)


async def serve(configured):
    import uvicorn
    from fastapi.responses import JSONResponse
    from sqlalchemy import text
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from src.ai_newsletter.app import app
    from src.ai_newsletter.database.engine import engine

    app.state.desktop_recovery = configured
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def protect(request, call_next):
        if request.method not in ("GET", "HEAD") and request.headers.get(
            "origin"
        ) not in (URL, "http://127.0.0.1:8080"):
            return JSONResponse({"detail": "Loopback origin required"}, status_code=403)
        if not configured and request.url.path.startswith(
            ("/login/google", "/auth/google", "/api/pipeline")
        ):
            return JSONResponse(
                {"detail": "Run dev keys to configure providers."}, status_code=503
            )
        return await call_next(request)

    @app.get("/local/ready")
    async def ready():
        async with engine.connect() as conn:
            database = await conn.scalar(text("SELECT current_database()"))
        if database != "dropread_app":
            return JSONResponse({}, status_code=503)
        return {
            "app": "DropRead original",
            "configured": configured,
            "mail": False,
            "tracing": False,
        }

    @app.get("/local/providers")
    async def providers():
        path = ROOT / "provider-status.json"
        return (
            json.loads(path.read_text())
            if configured and path.exists()
            else {"status": "Run dev keys to save and check provider access."}
        )

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=8080,
            proxy_headers=False,
            access_log=False,
            log_level="warning",
        )
    )
    task = asyncio.create_task(server.serve())
    while not task.done() and not (ROOT / "original.stop").exists():
        await asyncio.sleep(0.3)
    server.should_exit = True
    await task


if __name__ == "__main__":
    import msvcrt

    check_target(os.environ)
    with (ROOT / "original.lock").open("ab") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        data = keys(os.environ)
        os.environ.update(data)
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        try:
            asyncio.run(serve(bool(data)))
        except Exception as exc:
            print("Startup failure", type(exc).__name__)
            if not data:
                raise
            sys.exit(1)
