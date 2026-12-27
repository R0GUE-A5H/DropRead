"""Shared loopback Redis operations. SQL remains authoritative."""

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

client = redis.Redis(
    host="127.0.0.1",
    port=56379,
    decode_responses=True,
    socket_timeout=0.25,
    socket_connect_timeout=0.2,
    retry=Retry(NoBackoff(), 0),
)
FINISH = """
if redis.call('get',KEYS[1]) ~= ARGV[1] then return 0 end
if ARGV[2] ~= '' then redis.call('set',KEYS[2],ARGV[2],'EX',300) end
return redis.call('del',KEYS[1])
"""
LIMIT = """
local n=redis.call('incr',KEYS[1])
if n==1 then redis.call('expire',KEYS[1],60) end
return n
"""


def limited(scope, maximum=240):
    try:
        return client.eval(LIMIT, 1, "dropread:rate:" + scope) > maximum
    except redis.RedisError:
        return None
