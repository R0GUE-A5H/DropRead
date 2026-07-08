import asyncio
import logging
from datetime import UTC, datetime, timedelta

from newsapi.newsapi_client import NewsApiClient

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.orchestration.states import GraphState
from src.ai_newsletter.utils.shared import update_status

settings = get_settings()
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

newsapi = NewsApiClient(api_key=settings.newsapi_key)


async def node_tool_search(state: GraphState) -> dict:
    await update_status(state, "running", "Searching target industry news streams...")
    query = state.get("generated_query", "")
    fallback_query = state.get("fallback_query", "")
    one_week_ago = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%d")

    def _search(q: str):
        return newsapi.get_everything(
            q=q,
            language="en",
            sort_by="relevancy",
            from_param=one_week_ago,
            page_size=settings.news_page_num,
        )

    loop = asyncio.get_running_loop()

    async def _run(q: str):
        try:
            data = await loop.run_in_executor(None, _search, q)
        except Exception as e:
            logger.error(f"NewsAPI request failed for '{q}': {e}")
            return []
        if data.get("status") != "ok":
            logger.error(
                f"NewsAPI error for '{q}': {data.get('message', 'unknown error')}"
            )
            return []
        return data.get("articles", [])

    logger.info(f"NewsAPI query (primary): '{query}'")
    articles = await _run(query)

    if not articles and fallback_query:
        logger.info(
            f"Zero results for primary query, retrying with fallback: '{fallback_query}'"
        )
        articles = await _run(fallback_query)

    search_links = []
    search_snippets = {}
    for item in articles:
        url = item.get("url")
        if not url:
            continue
        search_links.append(url)
        search_snippets[url] = item.get("description") or item.get("content") or ""

    logger.info(f"NewsAPI retrieved {len(search_links)} target documents.")
    return {"search_links": search_links, "search_snippets": search_snippets}
