"""Application port and cache-aside policy for typed response values."""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import suppress
from random import uniform
from secrets import token_hex
from time import monotonic
from typing import Literal, Protocol

from pydantic import BaseModel, ValidationError

from observability.metrics import CACHE_LOOKUPS

logger = logging.getLogger(__name__)
CacheKind = Literal["question", "profile", "mood_aggregate"]
PREFIX = "olea:v1"


class CacheUnavailable(Exception):
    pass


class Cache(Protocol):
    async def get_or_load[T: BaseModel](
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        ttl: int,
        *,
        kind: CacheKind,
        model: type[T],
    ) -> T: ...

    async def discard(self, key: str) -> None: ...


class CacheStore(Protocol):
    async def read(self, key: str) -> str | None: ...
    async def reserve(self, key: str, owner: str, seconds: int) -> bool: ...
    async def publish(
        self, key: str, lock: str, owner: str, value: str, seconds: int
    ) -> None: ...
    async def release(self, key: str, owner: str) -> None: ...
    async def delete(self, key: str) -> None: ...


class CacheAside:
    def __init__(self, store: CacheStore, *, wait_seconds: float, lock_seconds: int):
        self.store = store
        self.wait_seconds = wait_seconds
        self.lock_seconds = lock_seconds
        self.counts: Counter[tuple[CacheKind, str]] = Counter()

    def _record(self, kind: CacheKind, result: Literal["hit", "miss"]) -> None:
        CACHE_LOOKUPS.labels(kind=kind, result=result).inc()
        event = f"cache_{result}"
        self.counts[kind, event] += 1
        logger.info("%s kind=%s count=%d", event, kind, self.counts[kind, event])

    async def _read[T: BaseModel](self, key: str, model: type[T]) -> T | None:
        raw = await self.store.read(key)
        if raw is None:
            return None
        try:
            return model.model_validate_json(raw)
        except ValidationError:
            # The lock holder can replace it. Do not delete a concurrent write.
            return None

    async def get_or_load[T: BaseModel](
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        ttl: int,
        *,
        kind: CacheKind,
        model: type[T],
    ) -> T:
        started = monotonic()
        try:
            existing = await self._read(key, model) if ttl > 0 else None
        except CacheUnavailable:
            self._record(kind, "miss")
            return await loader()
        if existing is not None:
            self._record(kind, "hit")
            return existing
        self._record(kind, "miss")
        if ttl <= 0:
            return await loader()

        owner = token_hex(16)
        lock = f"{key}:lock"
        try:
            acquired = await self.store.reserve(lock, owner, self.lock_seconds)
        except CacheUnavailable:
            return await loader()
        if not acquired:
            try:
                async with asyncio.timeout(self.wait_seconds):
                    while True:
                        await asyncio.sleep(0.025)
                        existing = await self._read(key, model)
                        if existing is not None:
                            return existing
            except (TimeoutError, CacheUnavailable):
                # No write after a wait timeout. The lock owner may still finish.
                return await loader()

        published = False
        try:
            try:
                # The previous owner may have published between GET and SET NX.
                existing = await self._read(key, model)
            except CacheUnavailable:
                return await loader()
            if existing is not None:
                return existing
            value = await loader()
            # Jitter only shortens TTL, so it cannot cross the local-day boundary.
            remaining = int(ttl * uniform(0.9, 1.0) - (monotonic() - started))
            if remaining > 0:
                try:
                    await self.store.publish(
                        key, lock, owner, value.model_dump_json(), remaining
                    )
                    published = True
                except CacheUnavailable:
                    pass
            return value
        finally:
            if not published:
                with suppress(CacheUnavailable):
                    await self.store.release(lock, owner)

    async def discard(self, key: str) -> None:
        with suppress(CacheUnavailable):
            await self.store.delete(key)


class DirectCache:
    """Use PostgreSQL alone if no optional cache was initialized."""

    async def get_or_load[T: BaseModel](
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        ttl: int,
        *,
        kind: CacheKind,
        model: type[T],
    ) -> T:
        return await loader()

    async def discard(self, key: str) -> None:
        return None
