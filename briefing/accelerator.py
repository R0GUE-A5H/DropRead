"""Loopback fixture cache. Only PostgreSQL can publish a job."""

import hashlib
import json
import time
import uuid

from src.ai_newsletter.services import accelerator as shared
from src.ai_newsletter.utils import telemetry


def key(owner, topic):
    from briefing.sources import CORPUS

    return (
        "dropread:excerpt:v1:"
        + hashlib.sha256(
            json.dumps([owner, topic, CORPUS], sort_keys=True).encode()
        ).hexdigest()
    )


def invalidate(owner, topic):
    k = key(owner, topic)
    shared.client.delete(k, k + ":lock")


def cached(owner, topic, compute):
    k = key(owner, topic)
    lock = k + ":lock"
    token = uuid.uuid4().hex
    deadline = time.monotonic() + 2
    try:
        while True:
            value = shared.client.get(k)
            if value is not None:
                telemetry.count("hits")
                return value
            if shared.client.set(lock, token, nx=True, ex=10):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("Retry through the durable job queue")
            time.sleep(0.04)
        value = shared.client.get(k)
    except shared.redis.RedisError:
        return compute(topic)
    publish = ""
    try:
        if value is not None:
            return value
        telemetry.count("misses")
        publish = compute(topic)
        return publish
    finally:
        try:
            shared.client.eval(shared.FINISH, 2, lock, k, token, publish or "")
        except shared.redis.RedisError:
            pass
