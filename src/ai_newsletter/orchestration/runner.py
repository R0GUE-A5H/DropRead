import logging

import httpx

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.orchestration.states import TopicAssessment

settings = get_settings()


async def run_pipeline(
    topic: str,
    digest_id: str,
    generated_query: str,
    pipeline_mode: str,
    assessment: TopicAssessment,
) -> dict:
    from src.ai_newsletter.orchestration import graph

    config = {"configurable": {"thread_id": digest_id}}
    return await graph.pipeline.ainvoke(
        {
            "topic": topic,
            "digest_id": digest_id,
            "generated_query": generated_query,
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


async def is_stale_topic(query_string: str):
    logger = logging.getLogger(__name__)
    logger.info(
        f"Cache aging window exceeded. Triage checking web trail velocity for: '{query_string}'"
    )

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                "https://serper.dev",
                json={"q": query_string, "num": 7},
                headers={
                    "X-API-KEY": settings.serper_api_key,
                    "Content-Type": "application/json",
                },
                timeout=5,
            )
            if resp.status_code != 200:
                logger.warning(
                    "Serper triage check timed out or failed. Falling back safely to serving old cache."
                )
                return True
            data = resp.json()
            news_items = data.get("news", [])

            if not news_items:
                logger.info(
                    "Zero recent articles found on the web trail. Topic is verified stale."
                )
                return True

            newest_article_date = news_items[0].get("date", "")
            print(f"Newest article date: {newest_article_date}")
            logger.info(
                f"Newest web article timestamp detected: '{newest_article_date}'"
            )

            fresh_markers = ["hour", "minute", "day ago", "days ago"]
            if any(marker in newest_article_date.lower() for marker in fresh_markers):
                if "days ago" in newest_article_date.lower():
                    try:
                        days = int(
                            [
                                int(s)
                                for s in newest_article_date.split()
                                if s.isdigit()
                            ][0]
                        )
                        if days >= 3:
                            logger.info(
                                f"Newest data is {days} days old. Settled trend. Keeping cache."
                            )
                            return True
                    except Exception:
                        pass

                        logger.info(
                            "Fresh dynamic breakout detected on the web wire! Voiding cache row to force re-scrape."
                        )
                        return False
    except Exception as e:
        logger.error(
            f"Freshness triage exception: {e}. Defaulting to safe cache response."
        )
        return True

    logger.info("❄️ No live breaking updates tracked. Topic remains cold.")
    return True
