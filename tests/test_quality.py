import json
from datetime import UTC, datetime, timedelta

import pytest

from src.ai_newsletter.orchestration.evidence import source_brief, weekly_summary

A = "https://one.invalid/1"
B = "https://two.invalid/2"
FACT = "Harbor bridge received a grant of 18 million pounds for steel decking."


def brief(*texts, topic="Harbor bridge funding", dates=None):
    pages = {
        url: dict(title="Harbor bridge", content=t)
        for url, t in zip((A, B), texts, strict=False)
    }
    return source_brief(pages, list(pages), topic, publication_dates=dates)


def test_mention_is_not_an_answer():
    assert not brief("Harbor bridge hosted the annual lantern festival this summer.")[0]
    assert not brief("The city offered funding to the new airport terminal.")[0]
    assert not brief(
        "Harbor bridge funding has not yet been disclosed.",
        topic="How much funding did Harbor bridge receive?",
    )[0]
    assert not brief(
        "Harbor bridge funding is the subject of this article.",
        topic="Harbor bridge insurance premiums",
    )[0]
    assert not brief("The local theater announced a change in programming.")[0]


def test_duplicate_and_conflicting_reports():
    body, refs = brief(FACT, FACT)
    assert body.count(FACT) == 1 and len(refs) == 1
    assert not brief(FACT, FACT.replace("18", "28"))[0]
    assert not brief(
        "Harbor bridge funding was approved by the city council.",
        "Harbor bridge funding was rejected by the city council.",
    )[0]


def test_freshness():
    today = datetime.now(UTC).date()
    assert not brief(FACT, dates={A: (today - timedelta(days=8)).isoformat()})[0]
    assert not brief(FACT, dates={A: (today + timedelta(days=1)).isoformat()})[0]
    assert not brief(FACT, topic="latest Harbor bridge funding")[0]
    assert brief(
        FACT, topic="latest Harbor bridge funding", dates={A: today.isoformat()}
    )[0]
    assert "date unknown" in brief(FACT)[0].lower()


@pytest.mark.parametrize(
    "claim",
    [
        "Harbor bridge funding was rejected.",
        "Harbor bridge funding was not approved.",
        "Harbor bridge funding was approved for 98 million.",
    ],
)
def test_contradictory_or_unsubstantiated_claim(claim):
    raw = json.dumps({"Executive summary": [dict(source="S01", text=claim)]})
    assert (
        weekly_summary(raw, {"S01": "Harbor bridge funding was approved."})
        == "LOW_SIGNAL_ERROR"
    )


def test_adapter_support_and_refusal():
    from answer_check import extract

    payload = {
        "canonical_title": "How much funding did Harbor bridge receive?",
        "validated_contents": json.dumps({"S03": FACT}),
    }
    assert FACT in weekly_summary(extract(payload), {"S03": FACT})
    payload["canonical_title"] = "Harbor bridge repairs"
    assert weekly_summary(extract(payload), {"S03": FACT}) == "LOW_SIGNAL_ERROR"


def test_invented_event_despite_subject_overlap():
    from src.ai_newsletter.orchestration.evidence import supported

    assert not supported(
        "Harbor bridge won an international design award. [S01]", {"S01": FACT}
    )


def test_partial_similarity_cannot_authorize_a_single_word():
    from src.ai_newsletter.orchestration.evidence import answers

    assert not answers(
        "Harbor bridge funding",
        "Harbor job openings climbed last year.",
        paraphrase=True,
    )


def test_review_packet_excludes_solutions_and_rejects_partial_support():
    from review import large_packet, reader_html, score_packet

    packet = large_packet()
    assert set(packet) == {"corpus", "citations", "version"}
    assert len(packet["corpus"]) == 200 and len(packet["citations"]) == 125
    assert "provisional" not in reader_html(packet)
    q = next(q for q, ids in packet["citations"].items() if ids)
    with pytest.raises(ValueError, match="citation"):
        score_packet(
            [
                dict(
                    query=q,
                    relevant="none",
                    version=packet["version"],
                    sufficient="no",
                    support="{}",
                )
            ],
            packet,
            {},
        )


async def test_desktop_dense_scores_stay_with_their_documents(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    import numpy as np

    from src.ai_newsletter.orchestration.nodes import rerank
    from src.ai_newsletter.services import cache

    encoder = Mock()
    encoder.encode.return_value = np.array([[1, 0], [0, 1], [1, 0]])
    monkeypatch.setenv("APP_ENV", "desktop")
    monkeypatch.setattr(cache, "_get_embedder", lambda: encoder)
    monkeypatch.setattr(rerank, "update_status", AsyncMock())
    flash = Mock(side_effect=AssertionError("unexpected in-place reorder"))
    monkeypatch.setattr(rerank, "_get_reranker", flash)
    state = {
        "topic": "vineyard",
        "state_result_page": {
            "wrong": {"content": "stone"},
            "right": {"content": "grapes"},
        },
    }
    result = await rerank.rerank_node(state)
    assert result["final_search_links"] == ["right", "wrong"]
    assert encoder.encode.call_args.args[0] == ["vineyard", "stone", "grapes"]
    flash.assert_not_called()
