import uuid

from fastapi import HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.ai_newsletter.database.schemas import EmailInfoSave
from src.ai_newsletter.models.models import Digest, ScheduledMail
from src.ai_newsletter.services.scheduler import next_delivery_dt


async def save_digest_mail(
    request: Request,
    digest_id: uuid.UUID,
    emailInfoSave: EmailInfoSave,
    db: AsyncSession,
):
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    await db.execute(
        update(Digest)
        .where(Digest.id == digest_id, Digest.user_id == uuid.UUID(user["id"]))
        .values(
            auto_digest=True,
            delivery_day=emailInfoSave.day,
            delivery_time=emailInfoSave.time,
            next_delivery=next_delivery_dt(emailInfoSave.day, emailInfoSave.time),
        )
    )
    await db.commit()
    return {"detail": "Subscribed"}


async def unsubscribe_digest_mail(
    request: Request,
    digest_id: uuid.UUID,
    db: AsyncSession,
):
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    await db.execute(
        update(Digest)
        .where(Digest.id == digest_id, Digest.user_id == uuid.UUID(user["id"]))
        .values(auto_digest=False)
    )
    cancelled = await db.scalars(
        update(ScheduledMail)
        .where(
            ScheduledMail.subscription == digest_id,
            ScheduledMail.subscription.in_(
                select(Digest.id).where(Digest.user_id == uuid.UUID(user["id"]))
            ),
            ScheduledMail.state.in_(["pending", "queued", "generating"]),
        )
        .values(state="cancelled", generation_token=None, lease_until=None)
        .returning(ScheduledMail.digest_id)
    )
    await db.execute(
        update(Digest)
        .where(
            Digest.id.in_(cancelled.all()),
            Digest.user_id == uuid.UUID(user["id"]),
            Digest.status == "running",
        )
        .values(status="failed", current_step="Subscription cancelled")
    )
    await db.commit()
    return {"detail": "Unsubscribed"}


async def get_subscription_status(
    request: Request,
    digest_id: uuid.UUID,
    db: AsyncSession,
):
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = await db.execute(
        select(Digest).where(
            Digest.id == digest_id,
            Digest.user_id == uuid.UUID(user["id"]),
        )
    )
    digest = result.scalar_one_or_none()
    if not digest:
        raise HTTPException(status_code=404, detail="Digest not found")
    return {
        "subscribed": digest.auto_digest,
        "day": digest.delivery_day,
        "time": digest.delivery_time,
    }
