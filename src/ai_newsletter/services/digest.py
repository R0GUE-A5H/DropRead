import logging
import os
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.ai_newsletter.models.models import Digest, ScheduledMail
from src.ai_newsletter.orchestration.evidence import cited_links, source_brief
from src.ai_newsletter.orchestration.nodes.gatekeeper import gatekeeper_check
from src.ai_newsletter.orchestration.runner import run_pipeline
from src.ai_newsletter.services.cache import (
    get_cached_digest,
    save_to_cache,
    scoped_key,
)
from src.ai_newsletter.services.generation import (
    LostClaim,
    current_claim,
    generation_session,
    owns,
)

logging.basicConfig(level=logging.INFO)


async def create_digest(
    topic: str,
    digest_id: str,
    user_id: str = "anon",
    skip_cache: bool = False,
    scheduled=False,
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
        async with generation_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(
                    status="failed",
                    current_step=getattr(assessment, "ui_error_message", None)
                    or "Topic validation failed.",
                    extra_data={
                        "rejection_reason": getattr(
                            assessment, "rejection_reason", "unavailable"
                        )
                    },
                )
            )
            await db.commit()
        return

    canonical_topic = gatekeeper_result["topic"]

    cached = None
    cache_key = scoped_key(
        user_id,
        topic,
        gatekeeper_result["final_cache_slug"],
        mode=gatekeeper_result["pipeline_mode"],
    )
    if not scheduled and not skip_cache and user_id != "anon":
        cached = await get_cached_digest(canonical_topic, cache_slug=cache_key)

    if cached:
        logger.info("Serving scoped cache entry.")
        async with generation_session() as db:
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
            plain_topic=topic,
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

        if (
            summary_text == "LOW_SIGNAL_ERROR"
            and os.getenv("APP_ENV") == "desktop"
            and not scheduled
        ):
            body, refs = source_brief(
                crawled_pages,
                [] if final_state.get("evidence_lines") == [] else valid_links,
                topic,
                final_state.get("publication_dates"),
                semantic=final_state.get("evidence_lines", ()),
                weekly=gatekeeper_result["pipeline_mode"] != "deep_dive",
            )
            step = "Source excerpts only" if body else "Insufficient evidence"
            async with generation_session() as db:
                await db.execute(
                    update(Digest)
                    .where(
                        Digest.id == uuid.UUID(digest_id),
                        Digest.user_id == uuid.UUID(str(user_id)),
                        Digest.status == "running",
                    )
                    .values(
                        status="ready",
                        current_step=step,
                        content=body
                        or (
                            "## Insufficient evidence\n\nThe available sources do not reliably answer this request. "
                            "Try a more specific topic or check again later."
                        ),
                        extra_data=refs,
                    )
                )
                await db.commit()
            return

        if not crawled_pages or not valid_links or not summary_text.strip():
            logger.warning(
                f"No valid content retrieved for digest: {digest_id}. Failing early."
            )
            async with generation_session() as db:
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
            async with generation_session() as db:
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

        async with generation_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(
                    content=final_state["synthesis_summary"],
                    status="ready",
                    extra_data=[
                        {
                            "url": url,
                            "published": final_state.get("publication_dates", {}).get(
                                url
                            ),
                            "title": f"[S{i:02}] {crawled_pages[url].get('title') or url}",
                        }
                        for i, url in cited_links(summary_text, valid_links)
                        if url in crawled_pages
                    ],
                )
            )
            if scheduled:
                claim = current_claim.get()
                if not claim or claim[0] != uuid.UUID(digest_id):
                    raise LostClaim
                published = await db.execute(
                    update(ScheduledMail)
                    .where(owns(*claim))
                    .values(state="pending", generation_token=None, lease_until=None)
                )
                if not published.rowcount:
                    raise LostClaim
            await db.commit()
        if user_id != "anon":
            try:
                await save_to_cache(canonical_topic, digest_id, cache_slug=cache_key)
            except Exception:
                logger.warning("Could not cache completed digest %s", digest_id)

    except LostClaim:
        raise
    except Exception as e:
        logger.error("Digest %s failed (%s)", digest_id, type(e).__name__)
        async with generation_session() as db:
            await db.execute(
                update(Digest)
                .where(Digest.id == uuid.UUID(digest_id))
                .values(status="failed", current_step="Generation failed")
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
    db: AsyncSession,
    user_id: str,
    topic: str,
    current_digest_id: uuid.UUID,
    *,
    page: int = 1,
):
    stmt = (
        select(Digest.id, Digest.created_at, Digest.content)
        .where(
            Digest.user_id == uuid.UUID(user_id),
            Digest.title == topic,
            Digest.id != current_digest_id,
            Digest.status == "ready",
        )
        .order_by(Digest.created_at.desc().nulls_last(), Digest.id.desc())
        .limit(21)
        .offset((page - 1) * 20)
    )
    result = await db.execute(stmt)
    return result.all()
