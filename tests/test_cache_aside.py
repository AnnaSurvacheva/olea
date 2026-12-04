import asyncio
import logging

import pytest
from pydantic import BaseModel

from core.cache import CacheAside, CacheUnavailable


class BufferStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.locks: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.waiter = asyncio.Event()
        self.available = True

    async def read(self, key: str) -> str | None:
        if not self.available:
            raise CacheUnavailable
        return self.values.get(key)

    async def reserve(self, key: str, owner: str, seconds: int) -> bool:
        if key in self.locks:
            self.waiter.set()
            return False
        self.locks[key] = owner
        return True

    async def publish(
        self, key: str, lock: str, owner: str, value: str, seconds: int
    ) -> None:
        assert self.locks[lock] == owner
        self.values[key] = value
        self.ttls[key] = seconds
        self.locks.pop(lock)

    async def release(self, key: str, owner: str) -> None:
        if self.locks.get(key) == owner:
            self.locks.pop(key)

    async def delete(self, key: str) -> None:
        if not self.available:
            raise CacheUnavailable
        self.values.pop(key, None)


class ExampleValue(BaseModel):
    value: str


async def test_concurrent_cache_miss_loads_once_and_a_later_hit_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = BufferStore()
    cache = CacheAside(store, wait_seconds=0.25, lock_seconds=3)
    key = "private-key-sentinel"
    calls = 0

    async def load() -> ExampleValue:
        nonlocal calls
        calls += 1
        await store.waiter.wait()
        return ExampleValue(value="private-value-sentinel")

    async def read() -> ExampleValue:
        return await cache.get_or_load(
            key, load, 120, kind="profile", model=ExampleValue
        )

    with caplog.at_level(logging.INFO, logger="core.cache"):
        pair = await asyncio.wait_for(asyncio.gather(read(), read()), timeout=2)
        assert pair == [ExampleValue(value="private-value-sentinel")] * 2
        assert (await read()).value == "private-value-sentinel"
    assert calls == 1
    assert 107 <= store.ttls[key] <= 120
    assert cache.counts["profile", "cache_miss"] == 2
    assert cache.counts["profile", "cache_hit"] == 1
    assert "cache_miss kind=profile count=2" in caplog.text
    assert "cache_hit kind=profile count=1" in caplog.text
    assert "private-" not in caplog.text


async def test_cache_falls_back_on_unavailable_or_wedged_lock_and_repairs_json() -> (
    None
):
    store = BufferStore()
    cache = CacheAside(store, wait_seconds=0.03, lock_seconds=3)
    key = "cache-key"
    store.values[key] = "{malformed"
    store.locks[f"{key}:lock"] = "wedged"
    calls = 0

    async def load() -> ExampleValue:
        nonlocal calls
        calls += 1
        return ExampleValue(value="fresh")

    async def read() -> ExampleValue:
        return await cache.get_or_load(
            key, load, 60, kind="question", model=ExampleValue
        )

    assert (await read()).value == "fresh"
    assert store.values[key] == "{malformed"
    store.available = False
    assert (await read()).value == "fresh"
    assert store.values[key] == "{malformed"
    store.available = True
    store.locks.clear()
    assert (await read()).value == "fresh"
    assert (await read()).value == "fresh"
    assert calls == 3
    assert store.values[key] == '{"value":"fresh"}'
