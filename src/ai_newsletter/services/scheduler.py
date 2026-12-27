import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import aliased

from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest, ScheduledMail, User
from src.ai_newsletter.services.digest import create_digest
from src.ai_newsletter.services.digest_email import MailOutcome, send_digest_email
from src.ai_newsletter.services.generation import generate_pending
from src.ai_newsletter.utils import telemetry

logger = logging.getLogger(__name__)
DAYS = {
    "Monday": 0,
    "Tuesday": 1,
    "Wednesday": 2,
    "Thursday": 3,
    "Friday": 4,
    "Saturday": 5,
    "Sunday": 6,
}


def next_delivery_dt(delivery_day: str, delivery_time: str) -> datetime:
    now = datetime.now(UTC)
    target_weekday = DAYS.get(delivery_day, 0)
    hour, minute = map(int, delivery_time.split(":"))

    days_ahead = (target_weekday - now.weekday()) % 7

    if days_ahead == 0 and (now.hour, now.minute) >= (hour, minute):
        days_ahead = 7

    next_dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    next_dt += timedelta(days=days_ahead)

    return next_dt.replace(tzinfo=None)


async def run_scheduled_digests():
    now = datetime.utcnow()
    logger.debug(f"Scheduler running at {now}")

    async with async_session() as db:
        result = await db.execute(
            select(Digest, User)
            .join(User, Digest.user_id == User.id)
            .where(
                Digest.auto_digest.is_(True),
                Digest.next_delivery <= now,
                Digest.status == "ready",
            )
        )
        # extract everything before session closes
        due = [
            {
                "id": d.id,
                "user_id": d.user_id,
                "title": d.title,
                "slot": d.next_delivery,
                "delivery_day": d.delivery_day,
                "delivery_time": d.delivery_time,
                "email": u.email,
            }
            for d, u in result.all()
        ]

    logger.debug(f"Found {len(due)} digests due")

    for item in due:
        try:
            async with async_session() as db:
                # Compare the exact observed slot. PostgreSQL rechecks this predicate
                # after waiting on any concurrent subscription update.
                claimed = await db.execute(
                    update(Digest)
                    .where(
                        Digest.id == item["id"],
                        Digest.auto_digest.is_(True),
                        Digest.status == "ready",
                        Digest.next_delivery == item["slot"],
                    )
                    .values(
                        next_delivery=next_delivery_dt(
                            item["delivery_day"], item["delivery_time"]
                        )
                    )
                )
                if not claimed.rowcount:
                    continue
                new_digest = Digest(
                    id=uuid.uuid4(),
                    user_id=item["user_id"],
                    title=item["title"],
                    content="",
                    status="running",
                    auto_digest=False,
                )
                db.add(new_digest)
                await db.flush()
                db.add(
                    ScheduledMail(
                        digest_id=new_digest.id,
                        subscription=item["id"],
                        slot=item["slot"].replace(tzinfo=UTC),
                        state="queued",
                    )
                )
                await db.commit()
        except Exception as exc:
            logger.error(
                "Scheduled digest %s failed (%s)", item["id"], type(exc).__name__
            )
    await generate_pending(create_digest)
    await dispatch_pending()


async def dispatch_pending():
    subscription = aliased(Digest)
    async with async_session() as db:
        result = await db.execute(
            select(Digest, User)
            .join(User, Digest.user_id == User.id)
            .join(ScheduledMail, ScheduledMail.digest_id == Digest.id)
            .join(subscription, subscription.id == ScheduledMail.subscription)
            .where(
                ScheduledMail.state == "pending",
                Digest.status == "ready",
                subscription.auto_digest.is_(True),
                subscription.user_id == Digest.user_id,
                User.email_notifications.is_(True),
            )
            .order_by(ScheduledMail.slot)
            .limit(50)
        )
        pending = [(d.id, u.email, d.title, d.content) for d, u in result.all()]
    for job, email, title, body in pending:
        # A crash after this commit could have occurred on either side of provider
        # acceptance. Never silently resend or report delivery in that case.
        async with async_session() as db:
            claimed = await db.execute(
                update(ScheduledMail)
                .where(
                    ScheduledMail.digest_id == job,
                    ScheduledMail.state == "pending",
                    ScheduledMail.subscription.in_(
                        select(Digest.id).where(Digest.auto_digest.is_(True))
                    ),
                )
                .values(state="indeterminate")
            )
            if not claimed.rowcount:
                continue
            await db.commit()
        try:
            with telemetry.span("mail.submit"):
                outcome = await send_digest_email(
                    to_email=email, topic=title, content=body, digest_id=str(job)
                )
        except (TimeoutError, ConnectionError) as exc:
            logger.warning("Mail outcome unavailable (%s)", type(exc).__name__)
            outcome = MailOutcome.UNKNOWN
        telemetry.count("mail_" + outcome.name.lower())
        async with async_session() as db:
            await db.execute(
                update(ScheduledMail)
                .where(
                    ScheduledMail.digest_id == job,
                    ScheduledMail.state == "indeterminate",
                )
                .values(state=outcome.value)
            )
            await db.execute(
                update(Digest)
                .where(Digest.id == job)
                .values(current_step=outcome.value)
            )
            await db.commit()
