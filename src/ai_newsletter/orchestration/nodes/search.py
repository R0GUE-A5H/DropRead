import logging

import httpx

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.orchestration.states import GraphState
from src.ai_newsletter.utils.shared import update_status

settings = get_settings()
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


async def node_tool_search(state: GraphState) -> dict:
    await update_status(state, "running", "Searching target industry news streams...")
    query = state.get("generated_query", "")
    mode = state.get("pipeline_mode", "news_roundup")
    endpoint = "news" if mode == "news_roundup" else "search"

    logger.info(f"Executing Query: '{query}' | Target Routing Endpoint: /{endpoint}")

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"https://google.serper.dev/{endpoint}",
            json={
                "q": query,
                "num": settings.serper_page_num,
                "autocorrect": False,
                "tbs": "qdr:w",
            },
            headers={
                "X-API-KEY": settings.serper_api_key,
                "Content-Type": "application/json",
            },
            timeout=45,
        )
        data = resp.json()

    search_links = []
    search_snippets = {}

    target_payload = data.get("organic", []) or data.get("news", [])

    for item in target_payload:
        url = item.get("link")
        if not url:
            continue
        if url.startswith("/goto?"):
            url = f"https://google.com{url}"
        elif url.startswith("/"):
            url = f"https://www.google.com{url}"
        search_links.append(url)
        search_snippets[url] = item.get("snippet", "")

    logger.info(f"Search successfully retrieved {len(search_links)} target documents.")
    return {"search_links": search_links, "search_snippets": search_snippets}
