from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from flashrank import Ranker, RerankRequest

from src.ai_newsletter.utils.shared import update_status

if TYPE_CHECKING:
    from src.ai_newsletter.orchestration.states import GraphState

logger = logging.getLogger(__name__)
MAX_CONTENT_CHARS = 1200
TOP_N = 6

_reranker: Ranker | None = None


def _get_reranker() -> Ranker:
    global _reranker
    if _reranker is None:
        logger.info("Loading reranker model...")
        _reranker = Ranker(max_length=512)
        logger.info("Reranker model loaded.")
    return _reranker


async def rerank_node(state: GraphState):
    await update_status(state, "running", "Ranking sources by relevance...")
    topic = state.get("topic", "")
    all_pages = state.get("state_result_page", {})
    validated_urls = state.get("final_search_links", [])

    pages = (
        {url: all_pages[url] for url in validated_urls if url in all_pages}
        if validated_urls
        else all_pages
    )

    if not pages:
        return {"final_search_links": [], "state_result_page": {}}

    pairs = []
    urls = []

    for url, data in pages.items():
        content = (data.get("content") or "")[:MAX_CONTENT_CHARS]
        title = data.get("title") or ""
        doc_text = f"{title}\n{content}".strip()
        pairs.append((topic, doc_text))
        urls.append(url)

    def _score():
        passages = [
            {"id": url, "text": doc_text}
            for url, doc_text in zip(urls, [p[1] for p in pairs], strict=True)
        ]
        request = RerankRequest(query=topic, passages=passages)
        return _get_reranker().rerank(request)

    loop = asyncio.get_running_loop()
    ranked_results = await loop.run_in_executor(None, _score)
    top_urls = [r["id"] for r in ranked_results[:TOP_N]]
    ranked_pages = {url: pages[url] for url in top_urls if url in pages}

    logger.info(
        f"Validated {len(all_pages)} -> {len(pages)}, reranked -> kept top {len(ranked_pages)}"
    )
    return {
        "final_search_links": top_urls,
        "state_result_page": ranked_pages,
    }
