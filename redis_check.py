"""Run only against the disposable local cache with unique namespaces."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import redis

from briefing import accelerator as fixture
from src.ai_newsletter.services import accelerator as a

scope = uuid.uuid4().hex


def check():
    rows = {}
    for enabled in [False, True]:
        calls = []

        def compute(topic, calls=calls):
            calls.append(topic)
            time.sleep(0.05)
            return "fixture"

        start = time.perf_counter()
        with ThreadPoolExecutor(10) as pool:
            result = list(
                pool.map(
                    lambda _, enabled=enabled: (
                        fixture.cached(scope, "test", compute)
                        if enabled
                        else compute("test")
                    ),
                    range(50),
                )
            )
        assert set(result) == {"fixture"} and len(calls) == (1 if enabled else 50)
        rows[str(enabled)] = dict(
            calls=len(calls), elapsed_ms=(time.perf_counter() - start) * 1000
        )
    k = fixture.key(scope, "test")
    assert 0 < a.client.ttl(k) <= 300
    assert fixture.key(scope, "Test") != k and fixture.key("other", "test") != k
    fixture.invalidate(scope, "test")
    lock = k + ":lock"
    a.client.set(lock, "old", px=50)
    time.sleep(0.1)
    assert a.client.set(lock, "new", ex=3, nx=True)
    assert not a.client.eval(a.FINISH, 2, lock, k, "old", "bad")
    assert a.client.get(lock) == "new" and not a.client.exists(k)
    with ThreadPoolExecutor(10) as pool:
        assert sum(pool.map(lambda _: a.limited(scope), range(250))) == 10
    with patch.object(
        a,
        "client",
        redis.Redis(
            host="127.0.0.1",
            port=1,
            socket_connect_timeout=0.1,
            retry=a.Retry(a.NoBackoff(), 0),
        ),
    ):
        assert (
            fixture.cached(scope, "test", compute) == "fixture"
            and a.limited(scope) is None
        )
    print(json.dumps(rows))


async def desktop_check():
    from src.ai_newsletter.services.desktop_cache import pointer, throttled

    key = uuid.uuid4().hex
    value = uuid.uuid4()
    await pointer(key, value)
    assert await pointer(key) == value
    assert await pointer(key + "other") is None
    assert [await throttled(key) for _ in range(6)] == [False] * 5 + [True]
    print("PASS: desktop Redis pointers and per-owner throttle")


if __name__ == "__main__":
    import asyncio

    check()
    asyncio.run(desktop_check())
