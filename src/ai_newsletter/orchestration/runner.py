import logging


import asyncio
from datetime import datetime, timezone

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.orchestration.states import TopicAssessment
from src.ai_newsletter.orchestration.nodes.search import newsapi

settings = get_settings()


async def run_pipeline(
    topic: str,
    digest_id: str,
    generated_query: str,
    pipeline_mode: str,
    assessment: TopicAssessment,
    fallback_query: str = "",
) -> dict:
    from src.ai_newsletter.orchestration import graph

    config = {"configurable": {"thread_id": digest_id}}
    return await graph.pipeline.ainvoke(
        {
            "topic": topic,
            "digest_id": digest_id,
            "generated_query": generated_query,
            "fallback_query": fallback_query,
            "pipeline_mode": pipeline_mode,
            "assessment": assessment,
            "search_links": [],
            "state_result_page": {},
            "final_search_links": [],
            "synthesis_summary": "",
            "search_snippets": {},
        },
        config=config,
    )


async def is_stale_topic(query_string: str) -> bool:
    logger = logging.getLogger(__name__)
    logger.info(
        f"Cache aging window exceeded. Triage checking web trail velocity for: '{query_string}'"
    )

    def _fetch():
        return newsapi.get_everything(
            q=query_string,
            sort_by="publishedAt",
            page_size=5,
            language="en",
        )

    loop = asyncio.get_running_loop()
    try:
        data = await loop.run_in_executor(None, _fetch)
    except Exception as e:
        logger.error(
            f"Freshness triage exception: {e}. Defaulting to safe cache response."
        )
        return True

    if data.get("status") != "ok":
        logger.warning(
            f"NewsAPI triage check failed: {data.get('message', 'unknown error')}. "
            "Falling back safely to serving old cache."
        )
        return True

    articles = data.get("articles", [])
    if not articles:
        logger.info(
            "Zero recent articles found on the web trail. Topic is verified stale."
        )
        return True

    newest_published = articles[0].get("publishedAt", "")
    logger.info(f"Newest web article timestamp detected: '{newest_published}'")

    try:
        newest_dt = datetime.fromisoformat(newest_published.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        logger.warning(
            f"Could not parse publishedAt '{newest_published}'. Defaulting to safe cache response."
        )
        return True

    age_in_days = (datetime.now(timezone.utc) - newest_dt).total_seconds() / 86400

    if age_in_days < 3:
        logger.info(
            f"Newest article is {age_in_days:.1f} days old. Fresh dynamic breakout detected — voiding cache to force re-scrape."
        )
        return False

    logger.info(
        f"Newest article is {age_in_days:.1f} days old. Settled trend. Keeping cache."
    )
    return True
