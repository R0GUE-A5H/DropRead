"""Recover committed manual requests under the desktop launcher's exclusive lock."""

import asyncio
import logging
import os
from contextlib import nullcontext

import asyncpg
from sqlalchemy import select, update

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest, ScheduledMail
from src.ai_newsletter.services.generation import (
    LostClaim,
    generation_session,
    manual_claim,
)
from src.ai_newsletter.utils import telemetry

logger = logging.getLogger(__name__)


def pending():
    return (Digest.status == "running") & ~select(ScheduledMail.digest_id).where(
        ScheduledMail.digest_id == Digest.id
    ).exists()


async def snapshot():
    # Capture before accepting HTTP requests. New submissions already have a task.
    async with async_session() as db:
        return list(
            await db.scalars(
                select(Digest.id)
                .where(pending())
                .order_by(Digest.created_at, Digest.id)
            )
        )


async def current_job(job):
    async with async_session() as db:
        return (
            await db.execute(
                select(Digest.title, Digest.user_id).where(Digest.id == job, pending())
            )
        ).first()


async def mark_failed(job):
    async with generation_session() as db:
        await db.execute(
            update(Digest)
            .where(Digest.id == job, pending())
            .values(status="failed", current_step="Recovery failed, please retry")
        )
        await db.commit()


async def recover(jobs, current, run, failed, *, skip_cache=True):
    for job in jobs:
        try:
            row = await current(job)
            if row:
                title, owner = row
                await run(title, str(job), user_id=str(owner), skip_cache=skip_cache)
        except LostClaim:
            logger.warning("Manual owner no longer active")
        except Exception as exc:
            logger.warning("Manual recovery failed (%s)", type(exc).__name__)
            try:
                await failed(job)
            except Exception:
                logger.error("Could not persist recovery failure")


slots = asyncio.Semaphore(4)


async def sweep(jobs, interval=30):
    """Revisit committed work after lost sessions or interrupted HTTP tasks."""
    while True:
        try:
            if jobs:
                await resume_manual(jobs)
        except Exception as exc:
            logger.warning("Manual resume unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(interval)
        try:
            jobs = await snapshot()
        except Exception as exc:
            jobs = []
            logger.warning("Manual scan unavailable (%s)", type(exc).__name__)


async def resume_manual(jobs, *, skip_cache=True, parent=None):
    from src.ai_newsletter.services.desktop_cache import leader

    for job in jobs:
        with telemetry.span("manual.generate", parent):
            async with (
                slots,
                (
                    leader(job)
                    if os.getenv("APP_ENV") == "desktop"
                    else nullcontext(True)
                ) as acquired,
            ):
                if acquired:
                    await run_owned(job, skip_cache)
                else:
                    telemetry.count("coalesced")


async def run_owned(job, skip_cache):
    from src.ai_newsletter.services.digest import create_digest

    settings = get_settings()
    for attempt in range(3):
        try:
            await _run_one(job, settings, create_digest, skip_cache)
            break
        except (
            asyncpg.PostgresError,
            asyncpg.InterfaceError,
            OSError,
            TimeoutError,
        ) as exc:
            logger.warning(
                "Manual lock connection unavailable (%s)", type(exc).__name__
            )
            if attempt < 2:
                await asyncio.sleep(2**attempt)


async def _run_one(job, settings, create_digest, skip_cache):
    # Dedicated session releases its lock on exit, including process death.
    # No transaction or pooled app connection spans provider work.
    conn = await asyncpg.connect(
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        user=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD,
        database=settings.POSTGRES_DB,
        timeout=5,
    )
    try:
        if await conn.fetchval(
            "SELECT pg_try_advisory_lock(hashtextextended($1::text, 0))",
            f"dropread:manual:{job}",
            timeout=5,
        ):
            token = manual_claim.set((job, conn))
            try:
                await recover(
                    [job],
                    current_job,
                    create_digest,
                    mark_failed,
                    skip_cache=skip_cache,
                )
            finally:
                manual_claim.reset(token)
    finally:
        await conn.close(timeout=5)
