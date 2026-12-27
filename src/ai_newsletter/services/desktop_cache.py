"""Optional loopback index. No article, account, topic or credential in Redis."""

import asyncio
import hashlib
import os
import uuid
from contextlib import asynccontextmanager

from src.ai_newsletter.services import accelerator


async def throttled(owner):
    if disabled():
        return False
    key = hashlib.sha256(owner.encode()).hexdigest()
    return await asyncio.to_thread(accelerator.limited, "desktop:" + key, 5)


async def pointer(slug, value=None):
    if disabled():
        return None
    key = "dropread:desktop:exact:" + slug
    try:
        if value is None:
            raw = await asyncio.to_thread(accelerator.client.get, key)
            return uuid.UUID(raw) if raw else None
        await asyncio.to_thread(accelerator.client.set, key, str(value), ex=300)
    except (accelerator.redis.RedisError, ValueError, UnicodeError):
        return None


def disabled():
    return os.getenv("DROPREAD_REDIS") == "off"


async def invalidate(slugs):
    if disabled() or not slugs:
        return
    try:
        await asyncio.to_thread(
            accelerator.client.delete,
            *("dropread:desktop:exact:" + key for key in slugs),
        )
    except accelerator.redis.RedisError:
        pass  # Deleted SQL rows make stale hints harmless.


@asynccontextmanager
async def leader(job):
    """Collapse duplicate worker attempts. Never grant database ownership here."""
    key = "dropread:desktop:flight:" + str(job)
    token = uuid.uuid4().hex
    if disabled():
        yield True
        return
    try:
        acquired = await asyncio.to_thread(
            accelerator.client.set, key, token, nx=True, ex=20
        )
    except accelerator.redis.RedisError:
        yield True
        return
    try:
        yield bool(acquired)
    finally:
        if acquired:
            try:
                await asyncio.to_thread(
                    accelerator.client.eval, accelerator.FINISH, 2, key, key, token, ""
                )
            except accelerator.redis.RedisError:
                pass
