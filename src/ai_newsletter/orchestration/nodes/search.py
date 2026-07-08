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

    one_week_ago = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%d")

    def _search():
        return newsapi.get_everything(
            q=query,
            language="en",
            sort_by="relevancy",
            from_param=one_week_ago,
            page_size=settings.news_page_num,
        )

    loop = asyncio.get_running_loop()
    try:
        data = await loop.run_in_executor(None, _search)
    except Exception as e:
        logger.error(f"NewsAPI request failed: {e}")
        return {"search_links": [], "search_snippets": {}}

    if data.get("status") != "ok":
        logger.error(f"NewsAPI error: {data.get('message', 'unknown error')}")
        return {"search_links": [], "search_snippets": {}}

    search_links = []
    search_snippets = {}

    for item in data.get("articles", []):
        url = item.get("url")
        if not url:
            continue
        search_links.append(url)
        search_snippets[url] = item.get("description") or item.get("content") or ""

    logger.info(f"NewsAPI retrieved {len(search_links)} target documents.")
    return {"search_links": search_links, "search_snippets": search_snippets}
