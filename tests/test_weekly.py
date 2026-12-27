import asyncio
from datetime import UTC, datetime

import pytest


async def test_crawl_keeps_finished_pages_on_deadline(monkeypatch):
    from src.ai_newsletter.orchestration.nodes import crawl

    async def fetch(url, snippet):
        if url.endswith("slow"):
            await asyncio.sleep(1)
        return {"url": url, "content": "completed"}

    monkeypatch.setattr(crawl, "is_safe_url", lambda u: True)
    monkeypatch.setattr(crawl, "crawl_one", fetch)
    result = await crawl.web_crawl(
        ["https://example.org/ok", "https://example.org/slow"], deadline=0.1
    )
    assert [p["content"] for p in result] == ["completed"]


def test_diverse_week():
    from src.ai_newsletter.orchestration.weekly import choose

    urls = [
        "https://a.test/1",
        "https://a.test/2",
        "https://b.test/1",
        "https://c.test/1",
    ]
    dates = dict(zip(urls, ["mon", "mon", "tue", "wed"], strict=True))
    pages = {u: dict(title="Different " + u) for u in urls}
    assert choose(urls, pages, dates, 3) == [urls[0], urls[2], urls[3]]
    pages[urls[2]]["title"] = pages[urls[0]]["title"] = (
        "A major new phone chip price increase"
    )
    assert urls[2] not in choose(urls, pages, dates, 4)


def test_feeds():
    from src.ai_newsletter.orchestration.weekly import parse_feed

    xml = b"<rss><channel><item><title>New smartphone launch</title><link>https://a.test/news</link><pubDate>Mon, 14 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>"
    assert (
        parse_feed(xml, "smartphone")[0]["publishedAt"]
        == datetime(2026, 12, 14, 12, tzinfo=UTC).isoformat()
    )
    assert not parse_feed(xml, "ocean")
    with pytest.raises(ValueError):
        parse_feed(b"<!DOCTYPE rss><rss/>", "test")


def test_only_verified_sections_and_cited_sources():
    from src.ai_newsletter.orchestration.evidence import cited_links, verified_summary

    text = "## Weekly timeline\n\nPhone sales increased. [S02]\n\n## What to watch\n\nInvented growth. [S09]"
    summary = verified_summary(text, {"S02": "Phone sales increased."})
    assert summary == "## Weekly timeline\n\nPhone sales increased. [S02]"
    assert cited_links(summary, ["a", "b"]) == [(2, "b")]


def test_topic_match_beats_unrelated_outlets():
    from src.ai_newsletter.orchestration.weekly import choose

    urls = [
        "https://phones.test/first",
        "https://cars.test/news",
        "https://phones.test/second",
    ]
    pages = dict(
        zip(
            urls,
            [
                {"title": "Smartphone price cuts"},
                {"title": "Car prices"},
                {"title": "Smartphones get new chips"},
            ],
            strict=True,
        )
    )
    assert choose(
        urls, pages, dict.fromkeys(urls, "mon"), 2, topic="smartphone market price"
    ) == [urls[0], urls[2]]


def test_timeline_checks_each_story_and_sorts_dates():
    import json

    from src.ai_newsletter.orchestration.evidence import weekly_summary

    sources = {
        "S01": "Published 2026-12-17 | Battery production increased",
        "S02": "Published 2026-12-15 | Mobile prices decreased",
    }
    body = weekly_summary(
        json.dumps(
            {
                "Weekly timeline": [
                    {"source": "S01", "text": "Battery production increased."},
                    {"source": "S02", "text": "Mobile prices decreased 80%."},
                    {"source": "S02", "text": "Mobile prices decreased."},
                    {"source": "S99", "text": "Invented."},
                ]
            }
        ),
        sources,
    )
    assert "80%" not in body and "S99" not in body
    assert body.index("2026-12-15") < body.index("2026-12-17")
    assert weekly_summary("{}", sources) == "LOW_SIGNAL_ERROR"


def test_price_formats_match_without_changing_values():
    from src.ai_newsletter.orchestration.evidence import supported

    evidence = {"S01": "Phone prices hit Rs 1,24,999 and increased 50 per cent."}
    assert supported("Phone prices reached 124,999 and increased 50%. [S01]", evidence)
    assert not supported("Phone prices increased 51%. [S01]", evidence)
    assert not supported("Phone prices reached 24,999. [S01]", evidence)


def test_publication_timestamp_is_not_event_evidence():
    import json

    from src.ai_newsletter.orchestration.evidence import weekly_summary

    raw = json.dumps(
        {
            "Weekly timeline": [
                {"source": "S01", "text": "Mobile phone launched on 2026-12-15."}
            ]
        }
    )
    assert (
        weekly_summary(
            raw, {"S01": "Published 2026-12-15 | Mobile phone launch announced."}
        )
        == "LOW_SIGNAL_ERROR"
    )


def test_publication_coverage_keeps_unknown_dates():
    from src.ai_newsletter.orchestration.weekly import coverage

    urls = ["https://news.test/a", "https://www.news.test/b", "https://other.test/c"]
    result = coverage(
        urls,
        {urls[0]: "2026-12-14", urls[1]: "2026-12-16"},
        datetime(2026, 12, 17).date(),
    )
    assert result["publishers"] == 2 and result["publication_days"] == 2
    assert result["unknown_dates"] == 1 and result["oldest_age_days"] == 3
