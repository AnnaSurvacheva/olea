import asyncio
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import OutOfMemoryError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core import health
from core.database import get_session
from core.settings import Settings
from infrastructure.redis import client as redis_client
from infrastructure.redis.client import RedisClient, create_redis_client
from main import create_app
from tests.auth.conftest import authenticated_headers
from users.infrastructure.models import UsersModel


def settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "environment": "test",
        "jwt_secret_key": SecretStr("redis-tests-key-not-for-deployment-12345"),
        "dummy_password_hash": "dummy-hash",
        "redis_url": SecretStr("redis://localhost:6379/0"),
        "readiness_timeout_seconds": 0.1,
        **overrides,
    }
    return Settings(**values)


def mock_redis() -> AsyncMock:
    # redis-py exposes sync protocol mixins whose asyncio calls return awaitables.
    raw = AsyncMock(spec=Redis)
    raw.ping = AsyncMock(return_value=True)
    raw.get = AsyncMock()
    raw.set = AsyncMock()
    return raw


@pytest.mark.parametrize(
    "url",
    [
        "https://default:secret-sentinel@redis:6379/0",
        "redis://default:secret-sentinel@redis:99999/0",
        "redis://default:secret-sentinel@redis:6379/no-db",
        "redis://default:secret-sentinel@redis:6379/0?socket_timeout=0",
        "redis:///0",
        "redis://redis:0/0",
    ],
)
def test_invalid_redis_url_rejects_unsafe_options_without_echoing_password(
    url: str,
) -> None:
    with pytest.raises(ValidationError, match="Redis URL") as error:
        settings(redis_url=SecretStr(url))
    assert "secret-sentinel" not in str(error.value)


def test_valid_redis_url_masks_password_and_uses_pool_configuration() -> None:
    configured = settings(
        redis_url=SecretStr("rediss://account:secret-sentinel@localhost:6380/2"),
        redis_max_connections=3,
        redis_socket_timeout=0.3,
        redis_socket_connect_timeout=0.2,
        redis_health_check_interval=12,
    )
    redis = create_redis_client(configured)
    pool = redis.connection_pool
    assert pool.max_connections == 3
    args = pool.connection_kwargs
    assert args["socket_timeout"] == 0.3
    assert args["socket_connect_timeout"] == 0.2
    assert args["health_check_interval"] == 12
    assert args["decode_responses"] is True
    assert args["db"] == 2
    assert "secret-sentinel" not in repr(configured) + configured.model_dump_json()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("redis_max_connections", 0),
        ("redis_socket_timeout", 0),
        ("redis_socket_connect_timeout", 30),
        ("redis_health_check_interval", 0),
        ("redis_circuit_breaker_seconds", 0),
        ("readiness_timeout_seconds", 10),
    ],
)
def test_redis_settings_reject_unbounded_values(field: str, value: int) -> None:
    with pytest.raises(ValidationError, match=field):
        settings(**{field: value})


async def test_liveness_never_probes_services_and_lifespan_closes_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_settings = settings()
    raw = mock_redis()
    factory_settings = []

    def make_redis(configured: Settings) -> Redis:
        factory_settings.append(configured)
        return raw

    postgres = AsyncMock()
    monkeypatch.setattr("main.create_redis_client", make_redis)
    monkeypatch.setattr(health, "probe_postgres", postgres)
    app = create_app(app_settings)

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        response = await http.get("/healthcheck")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    assert factory_settings == [app_settings]
    raw.ping.assert_not_awaited()
    postgres.assert_not_awaited()
    raw.aclose.assert_awaited_once()


async def test_readiness_bounds_both_probes_without_waiting_sequentially(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = {"postgres": asyncio.Event(), "redis": asyncio.Event()}
    concurrent: set[str] = set()

    async def blocked(name: str, other: str) -> None:
        started[name].set()
        await started[other].wait()
        concurrent.add(name)
        await asyncio.Event().wait()

    raw = mock_redis()

    async def ping() -> bool:
        await blocked("redis", "postgres")
        return True

    async def postgres() -> bool:
        await blocked("postgres", "redis")
        return True

    raw.ping.side_effect = ping
    monkeypatch.setattr("main.create_redis_client", lambda _: raw)
    monkeypatch.setattr(health, "probe_postgres", postgres)
    app = create_app(settings())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        response = await asyncio.wait_for(http.get("/readyz"), timeout=1)
    assert concurrent == {"postgres", "redis"}
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgres": "timeout", "redis": "timeout"}


async def test_readiness_ignores_optional_cache_and_rejects_read_only_security_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = mock_redis()
    secure_raw = mock_redis()
    cache.ping.side_effect = RedisConnectionError
    secure_raw.set.return_value = True
    monkeypatch.setattr(
        "main.create_redis_client",
        lambda _, security=False: secure_raw if security else cache,
    )
    monkeypatch.setattr(health, "probe_postgres", AsyncMock(return_value=True))
    app = create_app(settings(redis_security_url=SecretStr("redis://localhost:6379/3")))

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        assert (await http.get("/readyz")).status_code == 200
        secure_raw.set.side_effect = OutOfMemoryError
        assert (await http.get("/readyz")).status_code == 503
        cache.ping.assert_not_awaited()
    cache.aclose.assert_awaited_once()
    secure_raw.aclose.assert_awaited_once()


@pytest.mark.parametrize("failure", [RedisConnectionError, RedisTimeoutError])
async def test_cache_circuit_skips_attempts_and_probes_once_after_pause(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: type[Exception],
) -> None:
    now = 100.0
    monkeypatch.setattr(redis_client, "monotonic", lambda: now)
    raw = mock_redis()
    cache = RedisClient(raw, cooldown_seconds=5)
    raw.get.side_effect = failure("redis://user:secret-sentinel@localhost")

    with caplog.at_level(logging.WARNING):
        assert await cache.get_cached("cached") is None
        assert await cache.get_cached("cached") is None
        assert not await cache.set_cached("cached", "value", ttl_seconds=1)
    raw.get.assert_awaited_once()
    raw.set.assert_not_awaited()
    assert "Redis cache unavailable" in caplog.text
    assert "secret-sentinel" not in caplog.text

    now += 5
    started = asyncio.Event()
    release = asyncio.Event()

    async def recover(_: str) -> str:
        started.set()
        await release.wait()
        return "value"

    raw.get.side_effect = recover
    async with asyncio.TaskGroup() as group:
        probe = group.create_task(cache.get_cached("cached"))
        await started.wait()
        assert await cache.get_cached("cached") is None
        release.set()
    assert probe.result() == "value"
    raw.get.side_effect = None
    raw.get.return_value = "value"
    assert await cache.get_cached("cached") == "value"
    assert raw.get.await_count == 3


@pytest.mark.integration
async def test_redis_socket_timeout_when_peer_accepts_but_never_replies() -> None:
    connected = asyncio.Event()
    closed = asyncio.Event()

    async def blackhole(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            connected.set()
            await reader.read()
        finally:
            writer.close()
            await writer.wait_closed()
            closed.set()

    server = await asyncio.start_server(blackhole, "127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    configured = settings(
        redis_url=SecretStr(f"redis://127.0.0.1:{port}/0"),
        redis_socket_timeout=0.05,
        redis_socket_connect_timeout=0.1,
    )
    async with server, create_redis_client(configured) as redis:
        with pytest.raises(RedisTimeoutError):
            await asyncio.wait_for(redis.ping(), timeout=1)
    assert connected.is_set()
    await asyncio.wait_for(closed.wait(), timeout=1)


@dataclass(frozen=True)
class RedisTestKey:
    redis: Redis
    key: str


@pytest.fixture
async def live_redis() -> AsyncIterator[RedisTestKey]:
    url = os.getenv("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL to exercise an actual Redis server")
    async with create_redis_client(settings(redis_url=SecretStr(url))) as raw:
        key = f"olea-test:{uuid4().hex}"
        try:
            yield RedisTestKey(raw, key)
        finally:
            await raw.delete(key)


@pytest.mark.integration
async def test_real_redis_pool_reuses_connection_and_returns_text(
    live_redis: RedisTestKey,
) -> None:
    raw, key = live_redis.redis, live_redis.key
    cache = RedisClient(raw, cooldown_seconds=5)
    assert await cache.ping()
    pool = raw.connection_pool
    first = await pool.get_connection()
    await pool.release(first)
    assert await cache.set_cached(key, "строка", ttl_seconds=60)
    assert await cache.get_cached(key) == "строка"
    second = await pool.get_connection()
    try:
        assert second is first
    finally:
        await pool.release(second)


@pytest.mark.integration
async def test_redis_failure_keeps_profile_and_entries_available_with_live_db(
    monkeypatch: pytest.MonkeyPatch,
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = UsersModel(email="redis-health@example.com", role="user")
    session.add(user)
    await session.commit()
    raw = mock_redis()
    raw.ping.side_effect = RedisConnectionError("private redis credential")
    raw.get.side_effect = RedisConnectionError("private redis credential")
    app_settings = settings()
    sessions = async_sessionmaker(session.bind, expire_on_commit=False)

    async def postgres() -> bool:
        async with sessions() as db:
            return await db.scalar(select(1)) == 1

    async def request_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as db:
            yield db

    monkeypatch.setattr("main.create_redis_client", lambda _: raw)
    monkeypatch.setattr(health, "probe_postgres", postgres)
    app = create_app(app_settings)
    app.dependency_overrides[get_session] = request_session
    headers = await authenticated_headers(session, app_settings, user)

    with caplog.at_level(logging.WARNING):
        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as http,
        ):
            down = await http.get("/readyz")
            assert down.status_code == 503
            assert down.json() == {
                "status": "not_ready",
                "checks": {"postgres": "ok", "redis": "unavailable"},
            }
            assert (await http.get("/healthcheck")).status_code == 200
            profile = await http.get("/users/me", headers=headers)
            entries = await http.get("/entries", headers=headers)
            assert profile.status_code == entries.status_code == 200
            assert profile.json()["email"] == user.email
            assert entries.json() == {"items": [], "next_cursor": None}

            raw.ping.side_effect = None
            raw.ping.return_value = True
            recovered = await http.get("/readyz")
    assert recovered.status_code == 200
    assert recovered.json() == {
        "status": "ready",
        "checks": {"postgres": "ok", "redis": "ok"},
    }
    assert raw.ping.await_count == 2
    assert "private redis credential" not in caplog.text + down.text
    assert all(record.exc_info is None for record in caplog.records)
