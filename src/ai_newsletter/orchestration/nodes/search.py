import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from newsapi.newsapi_client import NewsApiClient

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.orchestration.states import GraphState
from src.ai_newsletter.orchestration.weekly import (
    LANGUAGE,
    choose,
    focus_terms,
    supplements,
    words,
)
from src.ai_newsletter.utils.shared import update_status

settings = get_settings()
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

newsapi = NewsApiClient(api_key=settings.newsapi_key)


async def node_tool_search(state: GraphState) -> dict:
    await update_status(state, "running", "Searching target industry news streams...")
    now = datetime.now(UTC)
    start = now - timedelta(days=7)
    queries = (
        state.get("generated_query"),
        state.get("plain_topic") or state["topic"],
        state.get("fallback_query"),
    )
    focus = sorted(focus_terms(state["topic"]))
    if focus and words(state["topic"]) & {"price", "prices", "pricing"}:
        anchor = " AND ".join(focus[:4])
        queries = (
            *queries,
            f"({anchor}) AND (price OR prices OR pricing OR costs OR shipments)",
        )
    groups = (
        await supplements(state["topic"]) if os.getenv("APP_ENV") == "desktop" else {}
    )
    headlines = {
        frozenset(words(i["title"].rsplit(" - ", 1)[0]))
        for i in groups.pop("google", [])
    }
    articles = []
    for query in dict.fromkeys(queries):
        if not query:
            continue
        try:
            data = await asyncio.wait_for(
                asyncio.to_thread(
                    newsapi.get_everything,
                    q=query,
                    language=LANGUAGE,
                    sort_by="relevancy",
                    from_param=start.strftime("%Y-%m-%d"),
                    page_size=100,
                ),
                timeout=12,
            )
        except Exception as exc:
            logger.warning("News search failed (%s)", type(exc).__name__)
            if getattr(exc, "get_code", lambda: None)() in {
                "rateLimited",
                "apiKeyExhausted",
                "apiKeyInvalid",
            }:
                break
            continue
        articles.extend(data.get("articles") or [])
    for group in groups.values():
        articles.extend(group)
    candidates = {}
    dates = {}
    for item in articles:
        url = item.get("url")
        try:
            published = datetime.fromisoformat(
                item.get("publishedAt") or item.get("seenAt") or ""
            )
            if (
                not url
                or urlsplit(url).scheme not in ("http", "https")
                or not urlsplit(url).hostname
            ):
                continue
        except (ValueError, TypeError):
            continue
        if not published.tzinfo or not start <= published <= now or url in candidates:
            continue
        candidates[url] = item
        if item.get("publishedAt"):
            dates[url] = published.astimezone(UTC).date().isoformat()
    # Google RSS links are redirects. Use matching headlines as a ranking signal only.
    ranked = sorted(
        candidates,
        key=lambda u: (
            frozenset(words(candidates[u].get("title") or "")) in headlines,
            dates.get(u, ""),
        ),
        reverse=True,
    )
    # Reserve up to three discovery slots for undated GDELT hits, never assign them a publication date.
    extra = [url for url in ranked if url not in dates][
        : min(3, settings.news_page_num // 5)
    ]
    links = choose(
        [url for url in ranked if url in dates],
        candidates,
        dates,
        settings.news_page_num - len(extra),
        topic=state["topic"],
    )
    links += choose(
        [url for url in ranked if url not in dates],
        candidates,
        {},
        settings.news_page_num - len(links),
    )
    return {
        "search_links": links,
        "publication_dates": {url: dates[url] for url in links if url in dates},
        "search_snippets": {
            url: candidates[url].get("description")
            or candidates[url].get("content")
            or ""
            for url in links
        },
    }
