"""Exercise the application scheduler with real SQL and offline adapters."""

import asyncio
import os
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text

from briefing.jobs import USER, guard
from coverage_local import command


async def manual_pipeline(job, original, canonical, *, crash=False):
    """Exercise the real PostgreSQL checkpoint across a hard process exit."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.graph import END, START, StateGraph

    from src.ai_newsletter.database.engine import SQLDATABASE_URL
    from src.ai_newsletter.orchestration.resume import run_saved

    def search(state):
        assert crash, "Completed search repeated after process restart"
        return {**state, "found": True}

    def synth(state):
        assert state["found"] and state["topic"] == "Solar storage"
        if crash:
            os._exit(19)
        return {**state, "complete": True}

    graph = StateGraph(dict)
    graph.add_node("search", search)
    graph.add_node("synth", synth)
    graph.add_edge(START, "search")
    graph.add_edge("search", "synth")
    graph.add_edge("synth", END)
    dsn = SQLDATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
        await saver.setup()
        pipe = graph.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": job}}
        data = dict(digest_id=job, plain_topic=original, topic=canonical)
        if crash:
            await pipe.ainvoke(data, config=config, durability="sync")
            raise AssertionError("Expected abrupt exit")
        result = await run_saved(pipe, data, config)
        assert result["complete"]
        assert await run_saved(pipe, data, config) == result


async def concurrent_manual_retry():
    from fastapi import BackgroundTasks, Request

    from src.ai_newsletter.database.engine import async_session
    from src.ai_newsletter.router import digest_router

    barrier = asyncio.Barrier(2)

    async def submit():
        request = Request(
            {
                "type": "http",
                "session": {"user": {"id": str(USER)}},
                "headers": [],
                "path": "/init",
                "method": "POST",
                "client": ("127.0.0.1", 80),
            }
        )
        tasks = BackgroundTasks()
        async with async_session() as db:
            await barrier.wait()
            await digest_router.init_pipeline(
                request=request, background_tasks=tasks, db=db, topic="Solar storage"
            )
        if tasks.tasks:
            from src.ai_newsletter.services import manual

            assert tasks.tasks[0].func is manual.resume_manual
        return len(tasks.tasks)

    with (
        patch.object(digest_router.templates, "TemplateResponse"),
        patch.dict(os.environ, APP_ENV="desktop", DROPREAD_REDIS="off"),
        patch("src.ai_newsletter.services.desktop_cache.throttled", return_value=False),
    ):
        counts = await asyncio.wait_for(asyncio.gather(submit(), submit()), timeout=20)
    assert sorted(counts) == [0, 1], counts
    print("PASS: competing manual retries scheduled exactly one task")


async def verify():
    guard(os.environ)
    if os.environ["POSTGRES_DB"] != "dropread_test":
        raise RuntimeError("Disposable target required")
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.ai_newsletter.database.engine import engine
    from src.ai_newsletter.services import scheduler

    barrier = asyncio.Barrier(2)
    original = AsyncSession.execute

    async def synchronize(self, stmt, *args, **kwargs):
        result = await original(self, stmt, *args, **kwargs)
        if (
            getattr(stmt, "is_select", False)
            and "JOIN users" in str(stmt)
            and "scheduled_mail" not in str(stmt)
            and barrier
        ):
            await asyncio.wait_for(barrier.wait(), timeout=5)
        return result

    sub = str(uuid4())
    async with engine.begin() as conn:
        await conn.execute(
            text("""INSERT INTO digests(id,user_id,title,content,status,auto_digest,next_delivery)
        VALUES (:sub,:owner,'Fixture schedule','', 'ready',true,(now() AT TIME ZONE 'UTC')-interval '1 hour')"""),
            dict(sub=sub, owner=USER),
        )

    # Verify transaction rollback at a real database boundary.
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE digests SET title='rollback probe' WHERE id=:id"),
                dict(id=sub),
            )
            raise RuntimeError("abort")
    except RuntimeError as exc:
        assert str(exc) == "abort"
    async with engine.connect() as conn:
        assert (
            await conn.scalar(
                text("SELECT title FROM digests WHERE id=:id"), dict(id=sub)
            )
            == "Fixture schedule"
        )
    from types import SimpleNamespace

    from src.ai_newsletter.services import digest

    assessment = SimpleNamespace(is_valid=True, security_risk_level="safe")
    gate = dict(
        topic="Fixture schedule",
        assessment=assessment,
        final_cache_slug="sample",
        generated_query="sample",
        fallback_query="",
        pipeline_mode="news_roundup",
    )
    pipeline = dict(
        state_result_page={"S01": {"title": "Source"}},
        final_search_links=["S01"],
        synthesis_summary="Offline evidence",
    )
    with (
        patch.object(digest, "gatekeeper_check", return_value=gate),
        patch.object(digest, "run_pipeline", return_value=pipeline),
        patch.object(digest, "save_to_cache"),
        patch(
            "resend.Emails.send", side_effect=[{"error": "rejected"}, {"id": "fixture"}]
        ) as send,
    ):
        with patch.object(AsyncSession, "execute", synchronize):
            await asyncio.gather(
                scheduler.run_scheduled_digests(), scheduler.run_scheduled_digests()
            )
        assert send.call_count == 1, send.call_count
        assert send.call_args.kwargs["options"]["idempotency_key"].startswith("digest/")
        assert send.call_args.args[0]["to"] == ["reader@example.invalid"]
        assert "Offline evidence" in send.call_args.args[0]["html"]
        async with engine.begin() as conn:
            step = await conn.scalar(
                text(
                    "SELECT current_step FROM digests WHERE title='Fixture schedule' AND NOT auto_digest"
                )
            )
            assert step == "Email rejected", step
            await conn.execute(
                text(
                    "UPDATE digests SET next_delivery=(now() AT TIME ZONE 'UTC')-interval '1 hour' WHERE id=:id"
                ),
                dict(id=sub),
            )
        await scheduler.run_scheduled_digests()
        async with engine.begin() as conn:
            steps = await conn.scalars(
                text(
                    "SELECT current_step FROM digests WHERE title='Fixture schedule' AND NOT auto_digest"
                )
            )
            assert sorted(steps) == ["Email accepted", "Email rejected"]
        # Explicit operator replay of a definite rejection reuses the exact same key.
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE scheduled_mail SET state='pending' WHERE state='Email rejected'"
                )
            )
        send.side_effect = [{"id": "replayed"}]
        await scheduler.dispatch_pending()
        assert (
            send.call_count == 3
            and send.call_args.kwargs == send.call_args_list[0].kwargs
        )

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE digests SET next_delivery=(now() AT TIME ZONE 'UTC')-interval '2 hours' WHERE id=:id"
                ),
                dict(id=sub),
            )
        with patch.object(scheduler, "dispatch_pending"):
            await scheduler.run_scheduled_digests()
        async with engine.begin() as conn:
            assert (
                await conn.scalar(
                    text("SELECT count(*) FROM scheduled_mail WHERE state='pending'")
                )
                == 1
            )
        send.side_effect = [{"id": "accepted-before-crash"}]
        real = scheduler.send_digest_email

        async def interrupt(**kw):
            await real(**kw)
            raise InterruptedError("Lost process before recording acceptance")

        try:
            with patch.object(scheduler, "send_digest_email", interrupt):
                await scheduler.dispatch_pending()
        except InterruptedError:
            pass
        else:
            raise AssertionError("Expected interruption")
        await scheduler.dispatch_pending()
        assert send.call_count == 4
        async with engine.begin() as conn:
            assert (
                await conn.scalar(
                    text(
                        "SELECT count(*) FROM scheduled_mail WHERE state='indeterminate'"
                    )
                )
                == 1
            )
        print(
            "PASS: pending recovery, stable retry key, ambiguous acceptance not resent"
        )
    # Kill a separate process immediately after it claims a due slot.
    import subprocess

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE digests SET next_delivery=(now() AT TIME ZONE 'UTC')-interval '3 hours' WHERE id=:id"
            ),
            dict(id=sub),
        )
    crash = subprocess.run(
        [*command(os.environ, "children"), __file__, "interrupt"], timeout=120
    )
    assert crash.returncode == 17, crash.returncode
    async with engine.begin() as conn:
        interrupted = await conn.scalar(
            text(
                "SELECT id FROM digests WHERE title='Fixture schedule' AND status='running'"
            )
        )
        assert interrupted
        assert (
            await conn.scalar(
                text(
                    "SELECT count(*) FROM scheduled_mail WHERE digest_id=:id AND state='generating'"
                ),
                dict(id=interrupted),
            )
            == 1
        )
        await conn.execute(
            text(
                "UPDATE scheduled_mail SET lease_until=now()-interval '1 second' WHERE digest_id=:id"
            ),
            dict(id=interrupted),
        )
    with (
        patch.object(digest, "gatekeeper_check", return_value=gate),
        patch.object(digest, "run_pipeline", return_value=pipeline) as generate,
        patch.object(digest, "save_to_cache"),
        patch("resend.Emails.send", return_value={"id": "recovered"}) as accepted,
    ):
        await asyncio.gather(
            scheduler.run_scheduled_digests(), scheduler.run_scheduled_digests()
        )
        assert generate.await_count == 1 and accepted.call_count == 1
        assert generate.await_args.kwargs["digest_id"] == str(interrupted)
        async with engine.begin() as conn:
            assert (
                await conn.scalar(
                    text("SELECT state FROM scheduled_mail WHERE digest_id=:id"),
                    dict(id=interrupted),
                )
                == "Email accepted"
            )
    print(
        "PASS: terminated scheduler process resumed once under the original digest ID"
    )

    # Cancellation must fence a running claim and release the UI from "running".
    from src.ai_newsletter.database.engine import async_session
    from src.ai_newsletter.services import generation
    from src.ai_newsletter.services.digest_mail import unsubscribe_digest_mail

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE digests SET next_delivery=(now() AT TIME ZONE 'UTC')-interval '4 hours' WHERE id=:id"
            ),
            dict(id=sub),
        )
    with (
        patch.object(scheduler, "generate_pending"),
        patch.object(scheduler, "dispatch_pending"),
    ):
        await scheduler.run_scheduled_digests()
    cancelled, token, _, _ = await generation.claim_next()
    assert await generation.heartbeat(cancelled, token)
    async with async_session() as session:
        await unsubscribe_digest_mail(
            SimpleNamespace(session={"user": {"id": USER}}), sub, session
        )
    assert not await generation.heartbeat(cancelled, token)
    context = generation.current_claim.set((cancelled, token))
    try:
        async with generation.generation_session():
            raise AssertionError("Cancelled claim still owns writes")
    except generation.LostClaim:
        pass
    finally:
        generation.current_claim.reset(context)
    async with engine.begin() as conn:
        assert (
            await conn.scalar(
                text("SELECT status FROM digests WHERE id=:id"), dict(id=cancelled)
            )
            == "failed"
        ), "Cancelled digest left running"
    print("PASS: renewal, unsubscribe and stale-write rejection")
    # A low-signal generation in the desktop profile may retain a source brief.
    # The same output must never enqueue mail or enter the cache.
    excerpt_id = str(uuid4())
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO digests(id,user_id,title,content,status) VALUES (:id,:owner,'Solar storage','','failed')"
            ),
            dict(id=excerpt_id, owner=USER),
        )
    await concurrent_manual_retry()
    interrupted = subprocess.run(
        [*command(os.environ, "children"), __file__, "interrupt-manual", excerpt_id],
        timeout=120,
    )
    assert interrupted.returncode == 18, interrupted.returncode
    interrupted = subprocess.run(
        [*command(os.environ, "children"), __file__, "interrupt-synth", excerpt_id],
        timeout=120,
    )
    assert interrupted.returncode == 19, interrupted.returncode
    link = "https://example.invalid/solar"
    sample = "Solar storage projects connected two local schools to a battery network this week."

    async def finish(**kwargs):
        await manual_pipeline(
            kwargs["digest_id"], kwargs["plain_topic"], kwargs["topic"]
        )
        return dict(
            state_result_page={link: {"content": sample}},
            final_search_links=[link],
            synthesis_summary="LOW_SIGNAL_ERROR",
        )

    with (
        patch.dict(os.environ, APP_ENV="desktop"),
        patch.object(digest, "gatekeeper_check", return_value=gate),
        patch.object(
            digest,
            "run_pipeline",
            side_effect=finish,
        ),
        patch.object(digest, "save_to_cache") as save,
    ):
        from src.ai_newsletter.services import manual

        jobs = [job for job in await manual.snapshot() if str(job) == excerpt_id]
        assert len(jobs) == 1
        await manual.resume_manual(jobs)
        assert excerpt_id not in {str(job) for job in await manual.snapshot()}
        print("PASS: committed manual request recovered from startup snapshot")
        save.assert_not_awaited()
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT status,current_step,content,extra_data,EXISTS(SELECT FROM scheduled_mail WHERE digest_id=:id) FROM digests WHERE id=:id"
                ),
                dict(id=excerpt_id),
            )
        ).one()
        assert row[0:2] == ("ready", "Source excerpts only") and sample in row[2]
        assert row[3][0]["url"] == link and not row[4]
    print("PASS: source excerpts persisted, no cache or mail")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE digests SET status='running' WHERE id=:id"),
            dict(id=excerpt_id),
        )
    pending = [job for job in await manual.snapshot() if str(job) == excerpt_id]
    assert len(pending) == 1
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold(*args, **kwargs):
        entered.set()
        await release.wait()

    with patch.object(digest, "create_digest", side_effect=hold) as generate:
        leader = asyncio.create_task(manual.resume_manual(pending))
        try:
            await asyncio.wait_for(entered.wait(), 10)
            await asyncio.wait_for(manual.resume_manual(pending), 5)
            generate.assert_awaited_once()
        finally:
            release.set()
            await leader
    print("PASS: competing recovery session skipped the active manual job")
    # Drop just this disposable worker's ownership connection during generation.
    from src.ai_newsletter.services.generation import LostClaim, generation_session

    fenced = asyncio.Event()

    async def disconnect(*args, **kwargs):
        async with engine.begin() as db:
            pid = await db.scalar(
                text(
                    "SELECT pid FROM pg_locks WHERE locktype='advisory' AND granted AND objsubid=1 AND classid::bigint=(hashtextextended(:key,0)>>32 & 4294967295) AND objid::bigint=(hashtextextended(:key,0) & 4294967295) AND database=(SELECT oid FROM pg_database WHERE datname=current_database())"
                ),
                {"key": f"dropread:manual:{excerpt_id}"},
            )
            assert pid and await db.scalar(
                text("SELECT pg_terminate_backend(:pid,5000)"), {"pid": pid}
            )
        try:
            async with generation_session() as db:
                await db.execute(
                    text("UPDATE digests SET current_step='STALE' WHERE id=:id"),
                    {"id": excerpt_id},
                )
                await db.commit()
        except LostClaim:
            fenced.set()

    with patch.object(digest, "create_digest", side_effect=disconnect):
        await manual.resume_manual(pending)
    assert fenced.is_set() and pending[0] in await manual.snapshot()
    with patch.object(digest, "create_digest") as replacement:
        await manual.resume_manual(pending)
        replacement.assert_awaited_once()
    print("PASS: disconnected owner fenced and replacement admitted")
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM digests WHERE id=:id"), dict(id=excerpt_id)
        )
    with patch.object(digest, "create_digest") as generate:
        await manual.resume_manual(pending)
        generate.assert_not_awaited()
    print("PASS: deleted manual job skipped after snapshot")
    from src.ai_newsletter.services.cache import get_cached_digest, scoped_key

    key = scoped_key(USER, "Solar storage", "solar")
    async with engine.begin() as conn:
        await conn.execute(
            text("""INSERT INTO digest_cache(id,topic,content,cache_slug,topic_embedding)
                    VALUES (:id,'Solar storage','Offline report',:key,
                    array_fill(0.01::real,ARRAY[384])::vector)"""),
            dict(id=uuid4(), key=key),
        )
    hit = await get_cached_digest("Solar storage", cache_slug=key)
    assert hit and hit["content"] == "Offline report"
    with patch.dict(os.environ, APP_ENV="desktop"):
        from src.ai_newsletter.services import accelerator

        with (
            patch.object(accelerator.client, "get", return_value=str(uuid4())),
            patch.object(accelerator.client, "set") as put,
        ):
            assert (await get_cached_digest("Solar storage", cache_slug=key))[
                "content"
            ] == "Offline report"
            put.assert_called_once()
    other = scoped_key(str(uuid4()), "Solar storage", "solar")
    assert await get_cached_digest("Solar storage", cache_slug=other) is None
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE digest_cache SET created_at=now()-interval '25 hours' WHERE cache_slug=:key"
            ),
            dict(key=key),
        )
    assert await get_cached_digest("Solar storage", cache_slug=key) is None
    print("PASS: scoped cache hit, owner isolation and expiry")
    await engine.dispose()
    print(
        "PASS: real scheduler concurrent claim, persisted rejection and next-slot acceptance"
    )


if __name__ == "__main__":
    import sys

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    if sys.argv[1:2] in (["interrupt-manual"], ["interrupt-synth"]):
        guard(os.environ)
        if os.environ["POSTGRES_DB"] != "dropread_test":
            raise RuntimeError("Disposable target required")
        from src.ai_newsletter.services import manual

        async def interrupt_manual():
            async def stop(topic, job, *, user_id, skip_cache):
                assert job == sys.argv[2] and topic == "Solar storage"
                assert user_id == str(USER) and skip_cache
                if sys.argv[1] == "interrupt-synth":
                    await manual_pipeline(job, topic, topic, crash=True)
                os._exit(18)

            jobs = [job for job in await manual.snapshot() if str(job) == sys.argv[2]]
            await manual.recover(jobs, manual.current_job, stop, manual.mark_failed)

        asyncio.run(interrupt_manual())
    elif sys.argv[1:] == ["interrupt"]:
        guard(os.environ)
        if os.environ["POSTGRES_DB"] != "dropread_test":
            raise RuntimeError("Disposable target required")
        from src.ai_newsletter.services import scheduler

        async def exit_at_generation(*args, **kwargs):
            os._exit(17)

        with (
            patch.object(scheduler, "create_digest", exit_at_generation),
            patch.object(scheduler, "dispatch_pending"),
        ):
            asyncio.run(scheduler.run_scheduled_digests())
    else:
        asyncio.run(verify())
