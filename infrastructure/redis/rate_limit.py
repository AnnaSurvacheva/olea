from math import ceil

from redis.asyncio import Redis
from redis.exceptions import RedisError

from core.rate_limit import RateLimitUnavailable

# One atomic operation avoids counters without expiry, including if the client
# disconnects. Rejected attempts never extend the window.
_TAKE = """
local count = redis.call('GET', KEYS[1])
if not count then
    redis.call('INCR', KEYS[1])
    redis.call('EXPIRE', KEYS[1], ARGV[2])
    return 0
end
local ttl = redis.call('PTTL', KEYS[1])
if ttl < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[2])
    ttl = redis.call('PTTL', KEYS[1])
end
if tonumber(count) >= tonumber(ARGV[1]) then
    return math.max(1, ttl)
end
redis.call('INCR', KEYS[1])
return 0
"""


class RedisRateLimiter:
    def __init__(self, client: Redis) -> None:
        self.client = client

    async def consume(self, key: str, limit: int, window: int) -> int:
        try:
            delay_ms = int(await self.client.eval(_TAKE, 1, key, limit, window))
        except (RedisError, OSError, TimeoutError) as exc:
            raise RateLimitUnavailable from exc
        return ceil(delay_ms / 1000)
