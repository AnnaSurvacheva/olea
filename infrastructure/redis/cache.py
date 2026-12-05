from collections.abc import Awaitable
from typing import cast

from fastapi import Request

from core.cache import Cache, DirectCache
from infrastructure.redis.client import RedisClient

_PUBLISH = """
if redis.call('GET', KEYS[2]) == ARGV[1] then
    redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
    redis.call('DEL', KEYS[2])
    return 1
end
return 0
"""
_RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""
direct_cache = DirectCache()


class RedisCacheStore:
    def __init__(self, redis: RedisClient) -> None:
        self.redis = redis

    async def read(self, key: str) -> str | None:
        return await self.redis.cache_command(
            lambda client: cast(Awaitable[str | None], client.get(key))
        )

    async def reserve(self, key: str, owner: str, seconds: int) -> bool:
        return bool(
            await self.redis.cache_command(
                lambda client: client.set(key, owner, nx=True, ex=seconds)
            )
        )

    async def publish(
        self,
        key: str,
        lock: str,
        owner: str,
        value: str,
        seconds: int,
    ) -> None:
        await self.redis.cache_command(
            lambda client: client.eval(_PUBLISH, 2, key, lock, owner, value, seconds)
        )

    async def release(self, key: str, owner: str) -> None:
        await self.redis.cache_command(
            lambda client: client.eval(_RELEASE, 1, key, owner)
        )

    async def delete(self, key: str) -> None:
        await self.redis.cache_command(lambda client: client.delete(key))


async def get_cache(request: Request) -> Cache:
    return cast(Cache, getattr(request.app.state, "cache", direct_cache))
