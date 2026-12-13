"""Shared Redis client. Network connections are opened on first use."""

import logging
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import cast
from uuid import uuid4

from fastapi import Request
from redis.asyncio import ConnectionPool, Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from core.cache import PREFIX, CacheUnavailable
from core.settings import Settings

logger = logging.getLogger(__name__)


def create_redis_client(settings: Settings, *, security: bool = False) -> Redis:
    url = settings.redis_security_url if security else None
    pool = ConnectionPool.from_url(
        (url or settings.redis_url).get_secret_value(),
        max_connections=settings.redis_max_connections,
        socket_timeout=settings.redis_socket_timeout,
        socket_connect_timeout=settings.redis_socket_connect_timeout,
        health_check_interval=settings.redis_health_check_interval,
        decode_responses=True,
        retry=Retry(NoBackoff(), 0),
    )
    return Redis.from_pool(pool)


class RedisClient:
    """Expose a real readiness probe and a fail-open path for optional caching."""

    def __init__(self, client: Redis, cooldown_seconds: float) -> None:
        self._client = client
        self._cooldown_seconds = cooldown_seconds
        self._retry_at: float | None = None
        self._probing = False

    async def aclose(self) -> None:
        await self._client.aclose()

    async def ping(self) -> bool:
        # Readiness bypasses the cache breaker so recovery is observed immediately.
        return bool(await self._client.ping())

    async def writable(self) -> bool:
        return bool(
            await self._client.set(f"{PREFIX}:probe:{uuid4().hex}", "1", ex=5, nx=True)
        )

    async def get_cached(self, key: str) -> str | None:
        """Treat a failed lookup as a miss so callers can read from PostgreSQL."""
        try:
            return await self.cache_command(
                lambda client: cast(Awaitable[str | None], client.get(key))
            )
        except CacheUnavailable:
            return None

    async def set_cached(self, key: str, value: str, *, ttl_seconds: int) -> bool:
        """Discard a cache write on failure. PostgreSQL remains authoritative."""
        try:
            return bool(
                await self.cache_command(
                    lambda client: client.set(key, value, ex=ttl_seconds)
                )
            )
        except CacheUnavailable:
            return False

    async def cache_command[T](self, operation: Callable[[Redis], Awaitable[T]]) -> T:
        retry_at = self._retry_at
        recovering = retry_at is not None
        if retry_at is not None:
            if self._probing or monotonic() < retry_at:
                raise CacheUnavailable
            self._probing = True
        try:
            result = await operation(self._client)
        except (RedisError, OSError, TimeoutError):
            if not recovering and self._retry_at is None:
                # Redis exceptions can include connection details; do not log them.
                logger.warning("Redis cache unavailable; use PostgreSQL")
            if recovering or self._retry_at is None:
                self._retry_at = monotonic() + self._cooldown_seconds
            raise CacheUnavailable from None
        else:
            if recovering:
                self._retry_at = None
            return result
        finally:
            if recovering:
                self._probing = False


async def get_redis(request: Request) -> RedisClient:
    return cast(RedisClient, request.app.state.redis)


async def get_security_redis(request: Request) -> RedisClient:
    return cast(RedisClient, request.app.state.security_redis)
