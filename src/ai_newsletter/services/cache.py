from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer
from sqlalchemy import func, select, text

from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest, DigestCache

logger = logging.getLogger(__name__)
_embedder: SentenceTransformer | None = None


def _get_embedder() -> SentenceTransformer:
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer

        _embedder = SentenceTransformer("BAAI/bge-small-en-v1.5")
    return _embedder


_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embedding")


def topic_prefix(owner, topic):
    return hashlib.sha256(json.dumps([str(owner), topic]).encode()).hexdigest() + ":"


def scoped_key(owner, topic, slug, *, mode="news_roundup", day=None):
    from src.ai_newsletter.core.config import get_settings
    from src.ai_newsletter.orchestration import prompts, weekly

    settings = get_settings()
    # Scope a rolling weekly search to the UTC day on which it started.
    feeds = weekly.FEEDS if os.getenv("APP_ENV") == "desktop" else {}
    payload = json.dumps(
        [
            "search-v6",
            "bge-small-en-v1.5",
            owner,
            topic,
            slug,
            mode,
            day or datetime.now(UTC).date().isoformat(),
            weekly.LANGUAGE,
            feeds,
            settings.news_page_num,
            settings.groq_model,
            prompts.GATEKEEPER_SYSTEM_PROMPT.template,
            prompts.synth_prompt.template,
            prompts.summarization_prompt.template,
        ],
        sort_keys=True,
    )
    return topic_prefix(owner, topic) + hashlib.sha256(payload.encode()).hexdigest()


async def embedding(topic):
    def encode():
        return _get_embedder().encode(topic, normalize_embeddings=True).tolist()

    return await asyncio.get_running_loop().run_in_executor(_executor, encode)


async def get_cached_digest(topic: str, cache_slug: str = "", threshold: float = 0.82):
    if cache_slug:
        from src.ai_newsletter.utils import telemetry

        desktop = os.getenv("APP_ENV") == "desktop"
        hint = None
        if desktop:
            from src.ai_newsletter.services.desktop_cache import pointer

            hint = await pointer(cache_slug)
        stmt = select(
            DigestCache.id,
            DigestCache.content,
            DigestCache.extra_data,
            DigestCache.topic,
            func.extract("epoch", func.now() - DigestCache.created_at).label(
                "age_seconds"
            ),
        ).where(
            DigestCache.cache_slug == cache_slug,
            DigestCache.created_at.between(
                func.now() - text("interval '24 hours'"), func.now()
            ),
        )
        async with async_session() as db:
            row = (
                (await db.execute(stmt.where(DigestCache.id == hint))).first()
                if hint
                else None
            )
            telemetry.count("hits" if row else "misses")
            if not row:
                row = (
                    await db.execute(
                        stmt.order_by(DigestCache.created_at.desc()).limit(1)
                    )
                ).first()
        if not row:
            return None
        if desktop and row.id != hint:
            await pointer(cache_slug, row.id)
        return dict(
            content=row.content,
            extra_data=row.extra_data,
            cached_topic=row.topic,
            similarity=1.0,
            age_seconds=float(row.age_seconds or 0),
        )
    query_vec = str(await embedding(topic))
    async with async_session() as db:
        stmt = text("""
            SELECT content, extra_data, topic,
                   1 - (topic_embedding <=> :vec) AS similarity,
                   EXTRACT(EPOCH FROM (NOW() - created_at)) AS age_seconds
            FROM digest_cache
            ORDER BY topic_embedding <=> :vec
            LIMIT 1
        """)
        row = (await db.execute(stmt, {"vec": query_vec})).first()
        if row and row.similarity >= threshold:
            logger.info("Embedding cache hit (%.3f)", row.similarity)
            return {
                "content": row.content,
                "extra_data": row.extra_data,
                "cached_topic": row.topic,
                "similarity": round(row.similarity, 3),
                "age_seconds": float(row.age_seconds)
                if row.age_seconds is not None
                else 0.0,
            }
        return None


async def save_to_cache(topic: str, digest_id: str, cache_slug: str = ""):
    vec = await embedding(topic)
    async with async_session() as db:
        result = await db.execute(
            select(Digest).where(Digest.id == uuid.UUID(digest_id)).with_for_update()
        )
        digest = result.scalar_one_or_none()
        if not digest or not digest.content:
            logger.warning(
                f"save_to_cache: digest {digest_id} not found or empty, skipping"
            )
            return
        cache_id = uuid.uuid4()
        await db.execute(
            DigestCache.__table__.insert().values(
                id=cache_id,
                topic=topic,
                topic_embedding=vec,
                cache_slug=cache_slug or None,
                content=digest.content,
                extra_data=digest.extra_data,
            )
        )
        await db.commit()
        if cache_slug and os.getenv("APP_ENV") == "desktop":
            from src.ai_newsletter.services.desktop_cache import pointer

            await pointer(cache_slug, cache_id)
        logger.info("Cached digest %s", digest_id)
