import asyncio
import logging
import os
from collections.abc import AsyncIterator
from secrets import token_hex
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import ConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.entities.login_result import LoginResult
from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.presentation.dependencies import (
    get_login_user,
    get_register_user,
    get_request_password_reset,
    get_reset_password,
)
from core.settings import Settings
from infrastructure.redis.cache import RedisCacheStore
from infrastructure.redis.client import RedisClient, create_redis_client
from infrastructure.redis.rate_limit import RedisRateLimiter
from main import create_app
from users.infrastructure.models import UsersModel


def auth_rate_settings() -> Settings:
    return Settings(
        environment="test",
        jwt_secret_key=SecretStr(token_hex(32)),
        dummy_password_hash="test-hash",
        auth_login_limit=2,
        auth_login_window_seconds=1,
        auth_register_limit=1,
        auth_register_window_seconds=1,
    )


@pytest.fixture
async def live_rate_redis() -> AsyncIterator[Redis]:
    url = os.getenv("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL for tests with real Redis")
    config = auth_rate_settings().model_copy(update={"redis_url": SecretStr(url)})
    async with create_redis_client(config) as client:
        yield client


@pytest.mark.integration
async def test_real_redis_counts_auth_by_ip_and_email_and_expires_the_window(
    live_rate_redis: Redis,
    caplog: pytest.LogCaptureFixture,
) -> None:
    login = AsyncMock()
    login.execute.return_value = LoginResult("access", "refresh", 60)
    register = AsyncMock()
    register.execute.return_value = {"id": 1, "email": "reg@example.com"}
    app = create_app(auth_rate_settings())
    app.state.rate_limiter = RedisRateLimiter(live_rate_redis)
    app.dependency_overrides[get_login_user] = lambda: login
    app.dependency_overrides[get_register_user] = lambda: register
    body = {"email": "case@example.com", "password": "TestPassword123"}
    async with (
        AsyncClient(
            transport=ASGITransport(app=app, client=("192.0.2.1", 8888)),
            base_url="http://test",
        ) as http,
        AsyncClient(
            transport=ASGITransport(app=app, client=("192.0.2.2", 8888)),
            base_url="http://test",
        ) as other_ip,
    ):
        first = await http.post("/auth/login", json=body)
        second = await http.post(
            "/auth/login",
            json={
                **body,
                "email": " Case@EXAMPLE.COM ",
            },
        )
        limited = await http.post(
            "/auth/login",
            json=body,
            headers={
                "X-Forwarded-For": "192.0.2.2",
            },
        )
        assert first.status_code == second.status_code == 200
        assert limited.status_code == 429 and limited.headers["retry-after"] == "1"
        assert limited.json() == {"detail": "Too many requests"}
        assert login.execute.await_count == 2
        assert (await other_ip.post("/auth/login", json=body)).status_code == 200
        assert (
            await http.post(
                "/auth/login",
                json={
                    **body,
                    "email": "different@example.com",
                },
            )
        ).status_code == 200

        registration = {**body, "email": "reg@example.com"}
        assert (await http.post("/auth/register", json=registration)).status_code == 201
        repeated = await http.post(
            "/auth/register",
            json={
                **body,
                "email": "different@example.com",
            },
        )
        assert repeated.status_code == 429 and repeated.headers["retry-after"] == "1"
        assert (
            await other_ip.post("/auth/register", json=registration)
        ).status_code == 201

        await asyncio.sleep(1.05)
        assert (await http.post("/auth/login", json=body)).status_code == 200
        assert (await http.post("/auth/register", json=registration)).status_code == 201
    assert body["email"] not in caplog.text


@pytest.mark.integration
async def test_real_redis_counter_is_atomic_under_concurrency(
    live_rate_redis: Redis,
) -> None:
    limiter = RedisRateLimiter(live_rate_redis)
    key = f"olea-test:rate:{token_hex(8)}"
    try:
        results = await asyncio.gather(
            *(limiter.consume(key, limit=3, window=10) for _ in range(12))
        )
        assert results.count(0) == 3
        assert all(1 <= result <= 10 for result in results if result != 0)
        assert await live_rate_redis.get(key) == "3"
        assert 0 < await live_rate_redis.ttl(key) <= 10
    finally:
        await live_rate_redis.delete(key)


@pytest.mark.integration
async def test_reset_limits_follow_the_account_and_token_across_ips(
    live_rate_redis: Redis,
) -> None:
    app = create_app(auth_rate_settings())
    app.state.rate_limiter = RedisRateLimiter(live_rate_redis)
    request_reset, confirm_reset = AsyncMock(), AsyncMock()
    app.dependency_overrides[get_request_password_reset] = lambda: request_reset
    app.dependency_overrides[get_reset_password] = lambda: confirm_reset
    for index in range(1, 7):
        async with AsyncClient(
            transport=ASGITransport(app=app, client=(f"192.0.2.{index}", 8888)),
            base_url="http://test",
        ) as client:
            requested = await client.post(
                "/auth/password-reset/request",
                json={"email": "reset@example.com"},
            )
            confirmed = await client.post(
                "/auth/password-reset/confirm",
                json={"token": "opaque-test-token", "new_password": "TestPassword123"},
            )
        assert requested.status_code == (202 if index <= 3 else 429)
        assert confirmed.status_code == (200 if index <= 5 else 429)
    assert request_reset.execute.await_count == 3
    assert confirm_reset.execute.await_count == 5


@pytest.mark.integration
async def test_admin_session_is_revoked_and_has_a_separate_login_limit(
    live_rate_redis: Redis, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = auth_rate_settings().model_copy(
        update={"argon2_time_cost": 1, "argon2_memory_cost": 8192}
    )
    password = "TestPassword123"
    hasher = Argon2PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    email = "admin-integration@example.com"
    session.add(
        UsersModel(email=email, role="admin", hashed_password=hasher.hash(password))
    )
    await session.commit()
    monkeypatch.setattr(
        "core.admin.AsyncSessionLocal",
        lambda: AsyncSession(session.bind, expire_on_commit=False),
    )
    app = create_app(settings)
    app.state.rate_limiter = RedisRateLimiter(live_rate_redis)
    app.state.security_redis = RedisClient(live_rate_redis, cooldown_seconds=5)

    async with AsyncClient(
        transport=ASGITransport(app=app, client=("192.0.2.98", 8888)),
        base_url="http://test",
    ) as client:
        body = {"username": email, "password": password}
        signed_in = await client.post("/admin/login", data=body)
        assert signed_in.status_code == 302
        admin_cookie = client.cookies.get("olea_admin")
        assert admin_cookie is not None
        assert (await client.get("/admin/")).status_code == 200
        assert (await client.get("/admin/logout")).status_code == 302
        client.cookies.set("olea_admin", admin_cookie, path="/admin")
        assert (await client.get("/admin/")).status_code == 302

        for _ in range(4):
            result = await client.post(
                "/admin/login", data={**body, "password": "IncorrectPassword123"}
            )
            assert result.status_code == 400
        assert (await client.post("/admin/login", data=body)).status_code == 429


@pytest.mark.integration
async def test_real_redis_old_lock_owner_cannot_overwrite_or_delete_successor(
    live_rate_redis: Redis,
) -> None:
    store = RedisCacheStore(RedisClient(live_rate_redis, cooldown_seconds=5))
    key = f"olea-test:lease:{token_hex(8)}"
    lock = f"{key}:lock"
    try:
        assert await store.reserve(lock, "first", 3)
        assert not await store.reserve(lock, "second", 3)
        # Remove the old lease to model expiry without waiting for wall time.
        await live_rate_redis.delete(lock)
        assert await store.reserve(lock, "second", 3)
        await store.release(lock, "first")
        await store.publish(key, lock, "first", "stale", 30)
        assert await store.read(key) is None
        assert await store.read(lock) == "second"
        await store.publish(key, lock, "second", "fresh", 30)
        assert await store.read(key) == "fresh"
        assert await store.read(lock) is None
    finally:
        await live_rate_redis.delete(key, lock)


async def test_login_fails_closed_before_use_case_when_redis_is_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    raw = AsyncMock()
    raw.eval.side_effect = ConnectionError("redis://user:secret-sentinel@localhost")
    config = auth_rate_settings().model_copy(
        update={"cors_allowed_origins": ["http://localhost:3000"]}
    )
    app = create_app(config)
    app.state.rate_limiter = RedisRateLimiter(raw)
    use_case = AsyncMock()
    app.dependency_overrides[get_login_user] = lambda: use_case
    app.dependency_overrides[get_register_user] = lambda: use_case
    with caplog.at_level(logging.INFO):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as http:
            response = await http.post(
                "/auth/login",
                json={"email": "x@example.com", "password": "TestPassword123"},
                headers={"Origin": "http://localhost:3000"},
            )
            assert (await http.get("/healthcheck")).status_code == 200
    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication temporarily unavailable"}
    assert response.headers["retry-after"] == "5"
    assert set(
        response.headers["access-control-expose-headers"].lower().split(", ")
    ) == {"retry-after", "x-error-code", "x-request-id"}
    use_case.execute.assert_not_awaited()
    assert "secret-sentinel" not in caplog.text + response.text


async def test_registration_uses_local_quota_during_redis_outage() -> None:
    app = create_app(auth_rate_settings().model_copy(update={"auth_register_limit": 1}))
    raw = AsyncMock()
    raw.eval.side_effect = ConnectionError
    app.state.rate_limiter = RedisRateLimiter(raw)
    use_case = AsyncMock()
    use_case.execute.return_value = {"id": 1, "email": "first@example.com"}
    app.dependency_overrides[get_register_user] = lambda: use_case
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        first = await http.post(
            "/auth/register",
            json={"email": "first@example.com", "password": "TestPassword123"},
        )
        second = await http.post(
            "/auth/register",
            json={"email": "second@example.com", "password": "TestPassword123"},
        )
    assert first.status_code == 201
    assert second.status_code == 429
    use_case.execute.assert_awaited_once()
