"""Durable scheduled generation. Database time is authoritative for every lease."""

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import timedelta

import asyncpg
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import aliased

from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest, ScheduledMail

logger = logging.getLogger(__name__)
lease = timedelta(seconds=90)
current_claim = ContextVar("current_claim", default=None)
manual_claim = ContextVar("manual_claim", default=None)


class LostClaim(Exception):
    pass


def owns(job, token):
    return and_(
        ScheduledMail.digest_id == job,
        ScheduledMail.state == "generating",
        ScheduledMail.generation_token == token,
        ScheduledMail.lease_until > func.now(),
    )


@asynccontextmanager
async def generation_session():
    """Lock and verify the specific claim before any graph or final digest write."""
    claim = current_claim.get()
    async with async_session() as db:
        if owner := manual_claim.get():
            job, connection = owner
            # Serialize with the next owner's write before validating the
            # dedicated lock session. A dead connection cannot reconnect here.
            valid = await db.scalar(
                select(Digest.id)
                .where(Digest.id == job, Digest.status == "running")
                .with_for_update()
            )
            if not valid:
                raise LostClaim
            try:
                await connection.fetchval("SELECT 1", timeout=3)
            except (
                asyncpg.PostgresError,
                asyncpg.InterfaceError,
                OSError,
                TimeoutError,
            ) as exc:
                raise LostClaim from exc
        if claim:
            valid = await db.scalar(
                select(ScheduledMail.digest_id).where(owns(*claim)).with_for_update()
            )
            if not valid:
                raise LostClaim
        yield db


async def claim_next():
    parent = aliased(Digest)
    async with async_session() as db:
        row = (
            await db.execute(
                select(ScheduledMail, Digest)
                .join(Digest, Digest.id == ScheduledMail.digest_id)
                .join(parent, parent.id == ScheduledMail.subscription)
                .where(
                    parent.auto_digest.is_(True),
                    parent.user_id == Digest.user_id,
                    or_(
                        ScheduledMail.state == "queued",
                        and_(
                            ScheduledMail.state == "generating",
                            ScheduledMail.lease_until <= func.now(),
                        ),
                    ),
                )
                .order_by(ScheduledMail.slot)
                .limit(1)
                .with_for_update(skip_locked=True, of=ScheduledMail)
            )
        ).first()
        if not row:
            return None
        intent, digest = row
        if intent.attempts >= 3:
            intent.state = "generation failed"
            intent.generation_token = intent.lease_until = None
            digest.status = "failed"
            digest.current_step = "Scheduled retry limit reached"
            await db.commit()
            return ()
        token = uuid.uuid4()
        intent.attempts += 1
        intent.state = "generating"
        intent.generation_token = token
        intent.lease_until = func.now() + lease
        digest.status = "running"
        digest.current_step = "Generating scheduled digest"
        item = (digest.id, token, digest.title, digest.user_id)
        await db.commit()
        return item


async def heartbeat(job, token):
    async with async_session() as db:
        result = await db.execute(
            update(ScheduledMail)
            .where(owns(job, token))
            .values(lease_until=func.now() + lease)
        )
        await db.commit()
        return result.rowcount == 1


async def generate_pending(generate, limit=25):
    for _ in range(limit):
        item = await claim_next()
        if item is None:
            return
        if not item:
            continue
        job, token, title, user = item
        context = current_claim.set((job, token))
        task = asyncio.create_task(
            generate(
                title, str(job), user_id=str(user), skip_cache=True, scheduled=True
            )
        )
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=25)
                if not task.done() and not await heartbeat(job, token):
                    break
            if task.done():
                await task
                # Successful publication already moved the row to pending in
                # the content transaction. A normal return without it is a refusal.
                async with async_session() as db:
                    await db.execute(
                        update(ScheduledMail)
                        .where(owns(job, token))
                        .values(
                            state="generation failed",
                            generation_token=None,
                            lease_until=None,
                        )
                    )
                    await db.commit()
        except LostClaim:
            logger.warning("Lost scheduled claim %s", job)
        except Exception as exc:
            logger.error(
                "Scheduled generation interrupted %s (%s)", job, type(exc).__name__
            )
        finally:
            current_claim.reset(context)
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
