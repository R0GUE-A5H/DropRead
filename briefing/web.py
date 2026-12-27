import asyncio
import json
import secrets
import time
from collections import deque
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from psycopg2 import OperationalError
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from briefing import jobs
from src.ai_newsletter.services.delivery import MailOutcome
from src.ai_newsletter.utils import telemetry

session = secrets.token_hex(32)
writes = deque()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def local(request: Request, call_next):
    start = time.perf_counter()
    with telemetry.span("fixture.request"):
        try:
            response = await guarded(request, call_next)
            if response.status_code >= 400:
                telemetry.count("errors")
            return response
        except Exception:
            telemetry.count("errors")
            raise
        finally:
            telemetry.count("requests")
            telemetry.duration("latency", time.perf_counter() - start)


async def guarded(request, call_next):
    if request.method != "GET" and (
        request.headers.get("origin")
        not in ("http://127.0.0.1:8000", "http://localhost:8000")
        or request.headers.get("x-dropread") != "demo"
    ):
        return Response(status_code=403)
    if request.method == "POST":
        from src.ai_newsletter.services.accelerator import limited

        distributed = await asyncio.to_thread(limited, jobs.USER)
        now = time.monotonic()
        while writes and writes[0] < now - 60:
            writes.popleft()
        if distributed or len(writes) >= 240:
            return Response(status_code=429)
        writes.append(now)
    response = await call_next(request)
    response.headers["X-Request-ID"] = str(uuid4())
    if request.url.path == "/":
        response.set_cookie(
            "fixture", session, httponly=True, samesite="strict", path="/events"
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


@app.get("/")
def home():
    return FileResponse("frontend/local.html")


@app.get("/local.js")
def script():
    return FileResponse("frontend/local.js", media_type="text/javascript")


@app.get("/live")
def live():
    return {"alive": True}


@app.get("/ready")
def ready():
    with jobs.db() as c:
        c.execute("SELECT 1 FROM demo.heartbeat WHERE seen>now()-interval '5 seconds'")
        if not c.fetchone():
            raise HTTPException(503)
    return {"dropread": "fixtures"}


class Submission(BaseModel):
    topic: str = Field(min_length=2, max_length=120)
    key: UUID
    fail: bool = False


@app.post("/jobs", status_code=202)
def post(data: Submission):
    if len(data.topic.strip()) < 2:
        raise HTTPException(422)
    try:
        return {
            "id": jobs.submit(jobs.USER, str(data.key), data.topic.strip(), data.fail)
        }
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@app.get("/jobs/{job}")
def status(job: UUID):
    with jobs.db() as c:
        c.execute(
            """SELECT j.state,j.tries,d.content,d.current_step,s.due,
        (SELECT json_build_object('id',o.job,'to',o.recipient,'body',o.body) FROM demo.outbox o JOIN demo.jobs r ON r.id=o.job
        WHERE r.subscription=j.id AND o.captured IS NOT NULL ORDER BY o.captured DESC LIMIT 1)
        FROM demo.jobs j JOIN digests d ON d.id=j.id LEFT JOIN demo.subscriptions s ON j.id=s.job
        WHERE j.id=%s AND j.owner=%s""",
            (str(job), jobs.USER),
        )
        row = c.fetchone()
        if not row:
            raise HTTPException(404)
        data = dict(
            zip(["state", "tries", "content", "step", "due", "mail"], row, strict=True)
        )
        if data["mail"]:
            data["mail"]["outcome"] = MailOutcome.CAPTURED.value
        return data


@app.post("/jobs/{job}/{action}")
def subscribe(job: UUID, action: str):
    if action in ("cancel", "retry"):
        if not jobs.transition(jobs.USER, str(job), action):
            raise HTTPException(409)
        return {"ok": True}
    with jobs.db() as c:
        params = (str(job), jobs.USER)
        if action == "subscribe":
            c.execute(
                """INSERT INTO demo.subscriptions SELECT id,now()+interval '7 days','UTC' FROM demo.jobs
            WHERE id=%s AND owner=%s AND state='ready' ON CONFLICT DO NOTHING""",
                params,
            )
        elif action == "due":
            c.execute(
                """UPDATE demo.subscriptions SET due=now() FROM demo.jobs WHERE job=id AND id=%s AND owner=%s""",
                params,
            )
            if not c.rowcount:
                raise HTTPException(409)
        else:
            raise HTTPException(404)
    return {"ok": True}


@app.exception_handler(TimeoutError)
async def busy(request, exc):
    return Response(status_code=503, headers={"Retry-After": "2"})


@app.exception_handler(OperationalError)
async def unavailable(request, exc):
    return Response(status_code=503)


@app.get("/events/{job}")
async def events(job: UUID, request: Request):
    if not secrets.compare_digest(
        request.cookies.get("fixture", "").encode(), session.encode()
    ):
        raise HTTPException(403)
    await asyncio.to_thread(status, job)

    async def updates():
        previous = None
        for _ in range(60):
            if await request.is_disconnected():
                break
            data = await asyncio.to_thread(status, job)
            message = json.dumps(data, default=str)
            if message != previous:
                yield f"event: progress\ndata: {message}\n\n"
                previous = message
            if data["state"] in ("ready", "failed", "cancelled"):
                break
            await asyncio.sleep(0.4)

    return StreamingResponse(updates(), media_type="text/event-stream")


@app.get("/metrics")
def metrics():
    with jobs.db() as c:
        c.execute("""SELECT count(*),coalesce(sum(tries),0),count(*) FILTER(WHERE state='failed'),
        coalesce(max(extract(epoch from now()-available)) FILTER(WHERE state='queued' AND available<now()),0),
        (select count(*) from demo.outbox where captured is not null),
        coalesce(sum(greatest(tries-1,0)),0),
        count(*) FILTER(WHERE state='queued'), count(*) FILTER(WHERE state='running'),
        (select count(*) from demo.outbox where captured is null) FROM demo.jobs""")
        return dict(
            zip(
                [
                    "jobs",
                    "attempts",
                    "failed",
                    "oldest_due_seconds",
                    "captured",
                    "retries",
                    "queued",
                    "running",
                    "pending_capture",
                ],
                c.fetchone(),
                strict=True,
            )
        )
