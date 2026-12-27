from __future__ import annotations

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from flashrank import Ranker, RerankRequest

from src.ai_newsletter.orchestration.ranking import bm25_index
from src.ai_newsletter.orchestration.weekly import choose
from src.ai_newsletter.utils.shared import update_status

if TYPE_CHECKING:
    from src.ai_newsletter.orchestration.states import GraphState

logger = logging.getLogger(__name__)
MAX_CONTENT_CHARS = 1200
TOP_N = 10
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")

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
        if "final_search_links" in state
        else all_pages
    )

    if not pages:
        return {"final_search_links": [], "state_result_page": {}}

    passages = []
    for url, data in pages.items():
        content = (data.get("content") or "")[:MAX_CONTENT_CHARS]
        title = data.get("title") or ""
        passages.append({"id": url, "text": f"{title}\n{content}".strip()})

    def _score():
        if os.getenv("APP_ENV") != "desktop":
            request = RerankRequest(query=topic, passages=passages)
            return [r["id"] for r in _get_reranker().rerank(request)]
        from src.ai_newsletter.services.cache import _get_embedder

        try:
            vectors = _get_embedder().encode(
                [topic] + [p["text"] for p in passages], normalize_embeddings=True
            )
            scores = vectors[1:] @ vectors[0]
            return [
                passages[i]["id"]
                for i in (-scores).argsort()
                if len(passages) <= TOP_N or scores[i] > 0.5
            ]
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            logger.warning("Dense ranking unavailable (%s)", type(exc).__name__)
            return bm25_index({p["id"]: (p["text"],) for p in passages})(topic)

    loop = asyncio.get_running_loop()
    ranked_results = await loop.run_in_executor(_executor, _score)
    top_urls = choose(
        ranked_results,
        pages,
        state.get("publication_dates", {}),
        TOP_N,
    )
    ranked_pages = {url: pages[url] for url in top_urls if url in pages}

    logger.info(
        f"Validated {len(all_pages)} -> {len(pages)}, reranked -> kept top {len(ranked_pages)}"
    )
    return {
        "final_search_links": top_urls,
        "state_result_page": ranked_pages,
    }
