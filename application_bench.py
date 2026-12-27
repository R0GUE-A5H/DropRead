"""In-process HTTP against create_app on a fresh, disposable cluster only."""

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from briefing.jobs import guard
from measurement import summarize


async def main():
    guard(os.environ)
    if (
        os.environ["POSTGRES_DB"] != "dropread_test"
        or os.environ["POSTGRES_PORT"] != "55432"
    ):
        raise RuntimeError("Disposable cluster required")
    os.environ["APP_ENV"] = "desktop"
    from src.ai_newsletter.app import create_app, get_current_user
    from src.ai_newsletter.database.engine import SQLDATABASE_URL, async_session, get_db
    from src.ai_newsletter.models.models import Digest, DigestCache, User
    from src.ai_newsletter.services import accelerator, cache, digest, manual
    from src.ai_newsletter.utils import telemetry

    app = create_app()
    smoke = "--smoke" in sys.argv
    if smoke:
        telemetry.marker = Path(sys.prefix) / "no-export"
    assert not telemetry.enabled(), "Stop monitoring before timing"
    real = accelerator.client
    if not smoke:
        assert real.ping()
    down = accelerator.redis.Redis(
        host="127.0.0.1",
        port=1,
        socket_connect_timeout=0.1,
        retry=accelerator.Retry(accelerator.NoBackoff(), 0),
    )
    acquisitions = {}
    waits = []

    class TimedSlots(asyncio.Semaphore):
        async def __aenter__(self):
            start = time.perf_counter()
            await super().__aenter__()
            waits.append((time.perf_counter() - start) * 1000)

    identities = {}

    async def identity(request: Request, db=Depends(get_db)):
        t = time.perf_counter()
        await db.connection()
        acquisitions[request.headers["x-sample"]] = (time.perf_counter() - t) * 1000
        actor = request.headers.get("x-fixture")
        if actor in identities:
            request.session["user"] = identities[actor]
        return await get_current_user(request, db)

    app.dependency_overrides[get_current_user] = identity

    async def check(state):
        return dict(
            assessment=SimpleNamespace(is_valid=True, security_risk_level="safe"),
            topic=state["topic"],
            final_cache_slug="fixture",
            pipeline_mode="news_roundup",
            generated_query="x",
            fallback_query="y",
        )

    active = peak = calls = 0

    async def generate(**kwargs):
        nonlocal active, peak, calls
        active += 1
        peak = max(peak, active)
        calls += 1
        try:
            await asyncio.sleep(0.05)
            url = "https://example.invalid/article"
            return dict(
                state_result_page={url: dict(title="Fixture")},
                final_search_links=[url],
                synthesis_summary="Synthetic article [S01]",
            )
        finally:
            active -= 1

    async def vector(_):
        return [0.01] * 384

    stamps = {}

    async def timed(scope, receive, send):
        async def observe(msg):
            if msg["type"] == "http.response.body" and not msg.get("more_body"):
                stamps[dict(scope["headers"])[b"x-sample"].decode()] = (
                    time.perf_counter()
                )
            await send(msg)

        await app(scope, receive, observe)

    transport = httpx.ASGITransport(app=timed, raise_app_exceptions=False)

    async def batch(name, n, mode="on", pool=5, slots=4):
        nonlocal peak, calls
        peak = calls = 0
        os.environ["DROPREAD_REDIS"] = mode
        accelerator.client = down if mode == "outage" else real
        manual.slots = TimedSlots(slots)
        engine = create_async_engine(
            SQLDATABASE_URL, pool_size=pool, max_overflow=0, pool_timeout=5
        )
        async_session.configure(bind=engine)
        identities.clear()
        users = [
            uuid4() for _ in range(1 if name in ("same", "topics", "limit") else n)
        ]
        pairs = [
            (
                users[i % len(users)],
                "Solar storage" + (str(i) if name == "topics" else ""),
            )
            for i in range(n)
        ]
        async with async_session() as db:
            for user in users:
                email = f"{user}@example.invalid"
                identities[str(user)] = dict(id=str(user), email=email)
                db.add(User(id=user, email=email, name="Synthetic"))
            if name == "warm":
                for user, topic in pairs:
                    slug = cache.scoped_key(str(user), topic, "fixture")
                    db.add(
                        DigestCache(
                            topic=topic,
                            cache_slug=slug,
                            content="Warm fixture",
                            extra_data=[],
                            topic_embedding=await vector(topic),
                        )
                    )
            await db.commit()
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8080",
            cookies={"csrf_token": "test"},
        ) as client:

            async def submit(i, user, topic):
                start = time.perf_counter()
                row = {"status": 0}
                try:
                    response = await asyncio.wait_for(
                        client.post(
                            "/api/pipeline/init",
                            data={"topic": topic},
                            headers={
                                "X-Fixture": str(user),
                                "X-Sample": str(i),
                                "X-CSRF-Token": "test",
                            },
                        ),
                        15,
                    )
                    row["status"] = response.status_code
                    match = re.search(r'id="row-([a-f0-9-]+)"', response.text)
                    if match and response.is_success:
                        row["job"] = match[1]
                except (TimeoutError, httpx.TimeoutException):
                    row["timeout"] = True
                except httpx.HTTPError:
                    row["transport_error"] = True
                end = time.perf_counter()
                row.update(
                    ms=(stamps.get(str(i), end) - start) * 1000,
                    with_background_ms=(end - start) * 1000,
                )
                return row

            if smoke:
                body = {"topic": "Solar storage"}
                path = "/api/pipeline/init"
                headers = {"X-Sample": "auth"}
                assert (
                    await client.post(path, data=body, headers=headers)
                ).status_code == 401
                headers["X-Fixture"] = str(users[0])
                assert (
                    await client.post(path, data=body, headers=headers)
                ).status_code == 403
                headers["X-CSRF-Token"] = "test"
                assert (
                    await client.post(path, data={"topic": "   "}, headers=headers)
                ).status_code == 422
            stamps.clear()
            acquisitions.clear()
            waits.clear()
            start = time.perf_counter()
            samples = await asyncio.gather(
                *(submit(i, *pair) for i, pair in enumerate(pairs))
            )
            elapsed = (time.perf_counter() - start) * 1000
            async with async_session() as db:
                jobs = list(
                    await db.scalars(select(Digest).where(Digest.user_id.in_(users)))
                )
                stored = {str(j.id): j for j in jobs}
                for sample, (owner, topic) in zip(samples, pairs, strict=True):
                    if key := sample.get("job"):
                        assert (
                            stored[key].user_id == owner and stored[key].title == topic
                        )
            if name == "warm" and jobs:
                target = jobs[0]
                path = f"/api/digests/{target.id}"
                headers = {
                    "X-Sample": "delete",
                    "X-CSRF-Token": "test",
                    "X-Fixture": str(target.user_id),
                }
                assert (
                    await client.delete(
                        path,
                        headers={
                            **headers,
                            "X-Fixture": str(
                                next(u for u in users if u != target.user_id)
                            ),
                        },
                    )
                ).status_code == 404
                assert (await client.delete(path, headers=headers)).status_code == 200
                async with async_session() as db:
                    assert not await db.scalar(
                        select(DigestCache.id).where(
                            DigestCache.cache_slug
                            == cache.scoped_key(
                                str(target.user_id), target.title, "fixture"
                            )
                        )
                    )
        await engine.dispose()
        return dict(
            case=name,
            acquisition_ms=list(acquisitions.values())[:n],
            slot_wait_ms=waits.copy(),
            redis=mode,
            pool=pool,
            slots=slots,
            concurrency=n,
            **summarize(samples),
            jobs=len(jobs),
            completed_jobs=sum(j.status == "ready" for j in jobs),
            failed_jobs=sum(j.status == "failed" for j in jobs),
            generated=calls,
            peak_generators=peak,
            batch_ms=elapsed,
            samples=samples,
        )

    scenarios = [
        ("same", 5),
        ("topics", 3),
        ("limit", 7),
        ("independent", 8),
        ("warm", 8),
        ("independent", 8, "off"),
        ("independent", 8, "outage"),
        ("warm", 8, "outage"),
        ("independent", 8, "on", 1),
        ("independent", 8, "on", 5, 1),
        ("same", 5, "off"),
    ]
    rows = []
    with (
        patch.object(digest, "gatekeeper_check", check),
        patch.object(digest, "run_pipeline", generate),
        patch.object(cache, "embedding", vector),
    ):
        if smoke:
            for name, n in [("same", 4), ("warm", 2)]:
                row = await batch(name, n, "off")
                assert row["errors"] == 0 and row["completed_jobs"] == (
                    1 if name == "same" else 2
                )
            print(
                "PASS original app auth, CSRF, validation, coalescing, deletion and cache isolation"
            )
            return
        await batch("startup", 2)
        for repeat in range(3):
            for case in scenarios if repeat % 2 == 0 else reversed(scenarios):
                row = await batch(*case)
                rows.append(dict(repeat=repeat, **row))
                print(case, row["status_codes"], row["completed_jobs"], flush=True)
    Path("docs/application-bench.json").write_text(json.dumps(rows, indent=2))
    for row in rows:
        assert row["errors"] == (2 if row["case"] == "limit" else 0), row[
            "status_codes"
        ]
        expected = 1 if row["case"] in ("same", "limit") else row["concurrency"]
        assert row["jobs"] == row["completed_jobs"] == expected
        assert row["generated"] == (0 if row["case"] == "warm" else expected)


if __name__ == "__main__":
    asyncio.run(main())
