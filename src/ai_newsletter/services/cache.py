import logging
import uuid

from sentence_transformers import SentenceTransformer
from sqlalchemy import select, text

from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest, DigestCache

logger = logging.getLogger(__name__)
_embedder: SentenceTransformer | None = None


def _get_embedder() -> SentenceTransformer:
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer("BAAI/bge-small-en-v1.5")
    return _embedder


async def get_cached_digest(topic: str, cache_slug: str = "", threshold: float = 0.82):
    async with async_session() as db:
        if cache_slug:
            exact_stmt = text("""
                SELECT content, extra_data, topic,
                       1.0 AS similarity,
                       EXTRACT(EPOCH FROM (NOW() - created_at)) AS age_seconds
                FROM digest_cache
                WHERE cache_slug = :slug
                ORDER BY created_at DESC
                LIMIT 1
            """)
            row = (await db.execute(exact_stmt, {"slug": cache_slug})).first()
            if row:
                logger.info(f"Exact cache_slug hit for: {cache_slug}")
                return {
                    "content": row.content,
                    "extra_data": row.extra_data,
                    "cached_topic": row.topic,
                    "similarity": 1.0,
                    "age_seconds": float(row.age_seconds)
                    if row.age_seconds is not None
                    else 0.0,
                }

        query_vec = str(
            _get_embedder().encode(topic, normalize_embeddings=True).tolist()
        )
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
            logger.info(f"Embedding cache hit ({row.similarity:.3f}) for: {topic}")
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
    vec = _get_embedder().encode(topic, normalize_embeddings=True).tolist()
    async with async_session() as db:
        result = await db.execute(
            select(Digest).where(Digest.id == uuid.UUID(digest_id))
        )
        digest = result.scalar_one_or_none()
        if not digest or not digest.content:
            logger.warning(
                f"save_to_cache: digest {digest_id} not found or empty, skipping"
            )
            return
        await db.execute(
            DigestCache.__table__.insert().values(
                topic=topic,
                topic_embedding=vec,
                cache_slug=cache_slug or None,
                content=digest.content,
                extra_data=digest.extra_data,
            )
        )
        await db.commit()
        logger.info(f"Cached topic: {topic} (slug: {cache_slug}) -> {digest_id}")
