import asyncio
from unittest.mock import AsyncMock, Mock

import pytest


def test_scope_can_purge_all_versions_for_one_topic():
    from src.ai_newsletter.services.cache import scoped_key, topic_prefix

    prefix = topic_prefix("alice", "wind")
    assert scoped_key("alice", "wind", "old").startswith(prefix)
    assert scoped_key("alice", "wind", "new").startswith(prefix)
    assert not scoped_key("bob", "wind", "new").startswith(prefix)
    assert not scoped_key("alice", "solar", "new").startswith(prefix)


async def test_sweep_retries_after_database_disconnect(monkeypatch):
    from src.ai_newsletter.services import manual

    run = AsyncMock(side_effect=asyncio.CancelledError)
    monkeypatch.setattr(manual, "resume_manual", run)
    monkeypatch.setattr(manual, "snapshot", AsyncMock(side_effect=[OSError(), [1]]))
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(manual.sweep([], interval=0), timeout=1)
    run.assert_awaited_once_with([1])


async def test_redis_coalesces_and_fails_open(monkeypatch):
    from src.ai_newsletter.services import desktop_cache as cache

    client = Mock()
    monkeypatch.setattr(cache.accelerator, "client", client)
    client.set.side_effect = [True, None, cache.accelerator.redis.ConnectionError()]
    async with cache.leader("job") as first:
        assert first
        async with cache.leader("job") as second:
            assert not second
    client.eval.assert_called_once()
    async with cache.leader("job") as fallback:
        assert fallback


def test_failed_measurements_are_counted():
    from measurement import summarize

    row = summarize(
        [
            {"status": 200, "ms": 1, "job": "a"},
            {"status": 429, "ms": 2},
            {"status": 200, "ms": 3},
            {"status": 0, "timeout": True, "ms": 8},
        ]
    )
    assert row["errors"] == 3 and row["timeouts"] == 1
    assert row["successes"] == 1 and row["p95_ms"] == 1
    assert summarize([])["p95_ms"] is None


async def test_flash_failure_uses_lexical_signal(monkeypatch):
    from src.ai_newsletter.orchestration.nodes import rerank
    from src.ai_newsletter.services import cache

    monkeypatch.setenv("APP_ENV", "desktop")
    monkeypatch.setattr(rerank, "_get_reranker", Mock(side_effect=OSError()))
    monkeypatch.setattr(cache, "_get_embedder", Mock(side_effect=RuntimeError()))
    monkeypatch.setattr(rerank, "update_status", AsyncMock())
    pages = {"a": {"title": "wind"}, "b": {"title": "solar"}}
    result = await rerank.rerank_node({"topic": "solar", "state_result_page": pages})
    assert result["final_search_links"] == ["b"]


def test_review_scores_all_strategies_and_multiple_targets():
    from evaluation import collection
    from review import reviewed_scores

    docs, labels = collection()
    assert len(docs) >= 200 and len(labels) >= 100
    series = {"first": {"ids": ["A", "B"], "ms": 1}, "second": {"ids": [], "ms": 2}}
    data = {name: series for name in ("bm25", "dense", "hybrid", "cross", "desktop")}
    rows = [dict(query="first", relevant="B C"), dict(query="second", relevant="none")]
    corpus = dict.fromkeys("ABC")
    result = reviewed_scores(rows, corpus, data)
    assert set(result) == set(data)
    for row in result.values():
        assert row["recall5"] == row["mrr10"] == 0.5
        assert row["precision5"] == 0.2 and row["abstention_recall"] == 1
        assert 0 < row["ndcg10"] < 0.5
    with pytest.raises(ValueError):
        reviewed_scores(rows[:-1], corpus, data)
    rows[0]["relevant"] = "unknown"
    with pytest.raises(ValueError):
        reviewed_scores(rows, corpus, data)


async def test_stale_session_does_not_switch_accounts():
    from fastapi import HTTPException

    from src.ai_newsletter.services.auth import get_current_user

    request = Mock(session={"user": {"id": "old", "email": "alias@example.invalid"}})
    result = Mock()
    result.scalar_one_or_none.return_value = Mock(id="replacement")
    with pytest.raises(HTTPException) as failure:
        await get_current_user(request, Mock(execute=AsyncMock(return_value=result)))
    assert failure.value.status_code == 401


async def test_uncertain_mail_does_not_block_next_claim(monkeypatch):
    from unittest.mock import MagicMock
    from uuid import uuid4

    from src.ai_newsletter.services import scheduler
    from src.ai_newsletter.services.digest_email import MailOutcome

    jobs = [
        (
            Mock(id=uuid4(), title="Test", content="Content"),
            Mock(email="sample@example.invalid"),
        )
        for _ in range(2)
    ]
    session = MagicMock()
    result = Mock(rowcount=1)
    result.all.return_value = jobs
    db = session.return_value.__aenter__.return_value
    db.execute = AsyncMock(return_value=result)
    monkeypatch.setattr(scheduler, "async_session", session)
    send = AsyncMock(side_effect=[TimeoutError(), MailOutcome.ACCEPTED])
    monkeypatch.setattr(scheduler, "send_digest_email", send)
    await scheduler.dispatch_pending()
    assert send.await_count == 2
    updates = [c.args[0].compile().params for c in db.execute.await_args_list]
    assert [r["current_step"] for r in updates if "current_step" in r] == [
        MailOutcome.UNKNOWN.value,
        MailOutcome.ACCEPTED.value,
    ]
