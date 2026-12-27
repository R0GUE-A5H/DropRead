import asyncio
import logging
import os
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    Request,
    Response,
)
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

import src.ai_newsletter.models.models as models
from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.database.engine import get_db
from src.ai_newsletter.services.digest import create_digest
from src.ai_newsletter.utils.limiter import limiter

settings = get_settings()
router = APIRouter()
TEMPLATE_DIR = Path(__file__).resolve().parent.parent.parent.parent / "frontend"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

logger = logging.getLogger(__name__)


def enqueue(tasks, digest, topic, user):
    if os.getenv("APP_ENV") == "desktop":
        from src.ai_newsletter.services.manual import resume_manual
        from src.ai_newsletter.utils import telemetry

        tasks.add_task(
            resume_manual, [digest.id], skip_cache=False, parent=telemetry.carrier()
        )
    else:
        tasks.add_task(create_digest, topic, str(digest.id), user_id=user["id"])


@router.post("/init")
@limiter.limit("5/minute")
async def init_pipeline(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
    topic: str = Form(..., min_length=3, max_length=200),
):
    user = request.session.get("user")
    if not user:
        response = Response(status_code=204)
        response.headers["HX-Trigger"] = "open-auth-modal"
        return response

    if os.getenv("APP_ENV") == "desktop":
        from src.ai_newsletter.services.desktop_cache import throttled

        if await throttled(str(user["id"])):
            return Response(status_code=429, headers={"Retry-After": "60"})
    topic = topic.strip()
    if not 3 <= len(topic) <= 200:
        return Response(status_code=422)

    def existing_response(item):
        r = templates.TemplateResponse(
            request=request,
            name="partials/status_badge.html",
            context={"request": request, "item": item},
        )
        r.headers["HX-Reswap"] = "outerHTML"
        r.headers["HX-Retarget"] = f"#row-{item.id}"
        return r

    def new_response(item):
        r = templates.TemplateResponse(
            request=request,
            name="partials/status_badge.html",
            context={"request": request, "item": item},
        )
        r.headers["HX-Reswap"] = "afterbegin"
        r.headers["HX-Retarget"] = "#digest-tbody"
        return r

    latest = (
        select(models.Digest)
        .where(
            models.Digest.user_id == uuid.UUID(user["id"]),
            models.Digest.title == topic,
        )
        .order_by(models.Digest.created_at.desc().nulls_last(), models.Digest.id.desc())
        .limit(1)
    )

    if os.getenv("APP_ENV") == "desktop":
        from src.ai_newsletter.services.cache import topic_prefix
        from src.ai_newsletter.services.desktop_cache import leader
        from src.ai_newsletter.utils import telemetry

        # Finish the authentication read before waiting on another request.
        await db.commit()
        async with leader("submit:" + topic_prefix(user["id"], topic)) as first:
            if not first:
                # A follower can reuse committed work without joining the user lock queue.
                for wait in (0.02, 0.06):
                    await asyncio.sleep(wait)
                    item = await db.scalar(latest)
                    if item and item.status in ("running", "ready"):
                        telemetry.count("coalesced")
                        return existing_response(item)
                    await db.rollback()
            return await submit(
                db,
                latest,
                topic,
                user,
                background_tasks,
                existing_response,
                new_response,
            )
    return await submit(
        db, latest, topic, user, background_tasks, existing_response, new_response
    )


async def submit(
    db, latest, topic, user, background_tasks, existing_response, new_response
):
    # Serialize the lookup and insert, including when the topic has no rows yet.
    await db.execute(
        select(models.User.id)
        .where(models.User.id == uuid.UUID(user["id"]))
        .with_for_update()
    )

    result = await db.execute(latest)
    digest = result.scalar_one_or_none()

    if digest:
        if digest.status == "ready" and digest.current_step != "Insufficient evidence":
            logger.info(f">>> Already ready: {digest.id}")
            return existing_response(digest)

        if digest.status == "running":
            logger.info(f">>> Already running: {digest.id}")
            return existing_response(digest)
        logger.info(f">>> Resuming failed digest: {digest.id}")
        await db.execute(
            update(models.Digest)
            .where(models.Digest.id == digest.id)
            .values(
                status="running",
                current_step="Resuming from last checkpoint...",
                content="",
            )
        )
        await db.flush()
        await db.refresh(digest)
        await db.commit()
        enqueue(background_tasks, digest, topic, user)
        return existing_response(digest)
    count_stmt = select(func.count(models.Digest.title.distinct())).where(
        models.Digest.user_id == uuid.UUID(user["id"])
    )
    total_topics = (await db.execute(count_stmt)).scalar()

    if total_topics >= 3:
        logger.warning("User hit topic limit")
        response = HTMLResponse("")
        response.headers["HX-Trigger"] = "topic-limit-reached"
        return response
    logger.info(">>> Creating NEW background tracking task now")
    digest = models.Digest(
        content="",
        user_id=uuid.UUID(user["id"]),
        title=topic,
        status="running",
    )
    db.add(digest)
    await db.flush()
    await db.refresh(digest)
    await db.commit()
    enqueue(background_tasks, digest, topic, user)
    return new_response(digest)
