import asyncio
from unittest.mock import AsyncMock

import pytest


async def test_recovery_continues_after_failure_and_skips_deleted_job():
    from src.ai_newsletter.services.manual import recover

    run = AsyncMock(side_effect=[ValueError(), None])
    current = AsyncMock(side_effect=[("first", "one"), None, ("last", "two")])
    failed = AsyncMock()
    await recover([1, 2, 3], current, run, failed)
    failed.assert_awaited_once_with(1)
    assert run.await_count == 2
    run.assert_awaited_with("last", "3", user_id="two", skip_cache=True)


async def test_shutdown_leaves_recovery_pending():
    from src.ai_newsletter.services.manual import recover

    failed = AsyncMock()
    with pytest.raises(asyncio.CancelledError):
        await recover(
            [1],
            AsyncMock(return_value=("topic", "owner")),
            AsyncMock(side_effect=asyncio.CancelledError),
            failed,
        )
    failed.assert_not_awaited()


async def test_resume_checks_requested_topic_when_canonical_title_changes():
    from types import SimpleNamespace

    from src.ai_newsletter.orchestration.resume import run_saved

    pipeline = AsyncMock()
    original = dict(digest_id="job", plain_topic="solar", topic="Solar storage")
    pipeline.aget_state.return_value = SimpleNamespace(values=original, next=("synth",))
    await run_saved(pipeline, {**original, "topic": "Solar batteries"}, {})
    pipeline.ainvoke.assert_awaited_once_with(None, config={})
    for mismatch in ({"digest_id": "other"}, {"plain_topic": "other"}):
        with pytest.raises(ValueError):
            await run_saved(pipeline, {**original, **mismatch}, {})
    pipeline.ainvoke.assert_awaited_once()
