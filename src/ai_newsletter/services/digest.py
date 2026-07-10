import logging
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest
from src.ai_newsletter.orchestration.nodes.gatekeeper import gatekeeper_check
from src.ai_newsletter.orchestration.runner import is_stale_topic, run_pipeline
from src.ai_newsletter.services.cache import get_cached_digest, save_to_cache

logging.basicConfig(level=logging.INFO)


async def create_digest(
    topic: str, digest_id: str, user_id: str = "anon", skip_cache: bool = False
):
    logger = logging.getLogger(__name__)

    gatekeeper_result = await gatekeeper_check({"topic": topic, "digest_id": digest_id})
    assessment = gatekeeper_result.get("assessment")

    if (
        not assessment
        or not assessment.is_valid
        or assessment.security_risk_level != "safe"
    ):
        logger.warning(
            f"Topic rejected: {assessment.rejection_reason if assessment else 'Unknown'}"
        )
        async with async_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(
                    status="failed",
                    current_step=assessment.ui_error_message
                    or "Topic validation failed.",
                    extra_data={"rejection_reason": assessment.rejection_reason},
                )
            )
            await db.commit()
        return

    canonical_topic = gatekeeper_result["topic"]

    cached = None
    if not skip_cache:
        cached = await get_cached_digest(
            canonical_topic, cache_slug=gatekeeper_result["final_cache_slug"]
        )

    if cached:
        age_in_days = cached.get("age_seconds", 0) / 86400

        if age_in_days > 3.0:
            logger.info(
                f"Cache is {age_in_days:.1f} days old. Verifying if topic is still stale..."
            )
            still_stale = await is_stale_topic(gatekeeper_result["generated_query"])

            if not still_stale:
                logger.info(
                    f"Topic '{canonical_topic}' is no longer stale. Proceeding to generate new digest."
                )
                cached = None
    if cached:
        logger.info("Serving fresh semantic cache entry for query match.")
        async with async_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(
                    content=cached["content"],
                    status="ready",
                    extra_data=cached["extra_data"],
                    current_step=f"Cached from: {cached['cached_topic']}",
                )
            )
            await db.commit()
        return
    try:
        final_state = await run_pipeline(
            topic=canonical_topic,
            digest_id=digest_id,
            generated_query=gatekeeper_result["generated_query"],
            fallback_query=gatekeeper_result["fallback_query"],
            pipeline_mode=gatekeeper_result["pipeline_mode"],
            assessment=assessment,
            user_id=user_id,
        )

        crawled_pages = final_state.get("state_result_page", {})
        valid_links = final_state.get("final_search_links", [])
        summary_text = final_state.get("synthesis_summary", "")

        if not crawled_pages or not valid_links or not summary_text.strip():
            logger.warning(
                f"No valid content retrieved for digest: {digest_id}. Failing early."
            )
            async with async_session() as db:
                await db.execute(
                    update(Digest)
                    .where(Digest.id == uuid.UUID(digest_id))
                    .values(status="failed", current_step="No valid sources found")
                )
                await db.commit()
            return

        if "LOW_SIGNAL_ERROR" in final_state.get("synthesis_summary", ""):
            logger.warning(
                f"Low signal error detected in digest: {digest_id}. Failing early."
            )
            async with async_session() as db:
                await db.execute(
                    update(Digest)
                    .where(Digest.id == uuid.UUID(digest_id))
                    .values(status="failed", current_step="Low signal error detected")
                )
                await db.commit()
            return

        logger.info(f">>> BG TASK SUCCESS: {digest_id}")
        logger.info(
            f"Pipeline complete. Pages: {len(final_state.get('state_result_page', {}))}"
        )
        logger.info(f"Summary length: {len(final_state.get('synthesis_summary', ''))}")

        async with async_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(
                    content=final_state["synthesis_summary"],
                    status="ready",
                    extra_data=[
                        {"url": url, "title": page_data["title"]}
                        for url, page_data in final_state["state_result_page"].items()
                    ],
                )
            )
            await db.commit()
        await save_to_cache(
            canonical_topic, digest_id, cache_slug=gatekeeper_result["final_cache_slug"]
        )

    except Exception as e:
        logger.error(f">>> BG TASK FAILED: {digest_id} - {e}", exc_info=True)
        async with async_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(status="failed", current_step=str(e)[:200])
            )
            await db.commit()


async def get_digests(db: AsyncSession, user_id: str):

    stmt = (
        select(Digest)
        .where(Digest.user_id == uuid.UUID(user_id))
        .order_by(Digest.created_at.desc())
    )
    result = await db.execute(stmt)
    digests = result.scalars().all()

    return digests


async def get_digest_by_id(
    db: AsyncSession, digest_id: uuid.UUID, user_id: uuid.UUID
) -> Digest | None:
    stmt = select(Digest).where(Digest.id == digest_id).where(Digest.user_id == user_id)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_digests_per_topic(db: AsyncSession, user_id: str):
    stmt = (
        select(Digest)
        .where(Digest.user_id == uuid.UUID(user_id))
        .distinct(Digest.title)
        .order_by(Digest.title, Digest.created_at.asc())
    )
    result = await db.execute(stmt)
    digests = result.scalars().all()

    return sorted(digests, key=lambda d: d.created_at, reverse=True)


async def get_past_digests_by_topic(
    db: AsyncSession, user_id: str, topic: str, current_digest_id: uuid.UUID
):
    stmt = (
        select(Digest)
        .where(
            Digest.user_id == uuid.UUID(user_id),
            Digest.title == topic,
            Digest.id != current_digest_id,
            Digest.status == "ready",
        )
        .order_by(Digest.created_at.desc())
    )
    result = await db.execute(stmt)
    return result.scalars().all()
