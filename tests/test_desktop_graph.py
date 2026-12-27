from unittest.mock import AsyncMock, Mock

import numpy as np


def test_empty_lexical_evidence():
    from src.ai_newsletter.orchestration.ranking import bm25_index

    assert bm25_index({})("q") == []
    assert bm25_index({"a": ("...",)})("q") == []


def test_citation_audit_distinguishes_relevance_from_copying(monkeypatch):
    import measurement

    monkeypatch.setattr(measurement, "render", lambda _: "[S01] Title\nchanged")
    assert measurement.citation_checks([("a", "S01"), ("b", None)]) == {
        "cited": 2,
        "matching_target": 1,
        "exact_excerpts": 0,
        "citations_on_unsupported_queries": 1,
    }


async def test_desktop_fuses_validated_only(monkeypatch):
    from src.ai_newsletter.orchestration.nodes import rerank
    from src.ai_newsletter.services import cache

    monkeypatch.setenv("APP_ENV", "desktop")
    monkeypatch.setattr(rerank, "update_status", AsyncMock())
    encoder = Mock()
    encoder.encode.return_value = np.array([[1, 0], [0, 1], [1, 0]])
    monkeypatch.setattr(cache, "_get_embedder", lambda: encoder)
    ranker = Mock()
    ranker.rerank.return_value = [{"id": "https://a.test"}, {"id": "https://b.test"}]
    monkeypatch.setattr(rerank, "_get_reranker", lambda: ranker)
    state = dict(
        topic="battery",
        final_search_links=["https://a.test", "https://b.test"],
        state_result_page={
            "https://a.test": {"content": "wind"},
            "https://b.test": {"content": "battery"},
            "https://c.test": {"content": "battery battery"},
        },
    )
    result = await rerank.rerank_node(state)
    assert result["final_search_links"] == ["https://b.test", "https://a.test"]
    encoder.encode.assert_called_once()
    state["final_search_links"] = []
    assert not (await rerank.rerank_node(state))["final_search_links"]
