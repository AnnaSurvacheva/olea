"""Reusable fixtures for authentication tests."""

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Self
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import jwt.api_jwt
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.jwt_service import JwtTokenService
from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.infrastructure.refresh_token_service import OpaqueRefreshTokenService
from auth.infrastructure.repositories.refresh_token_repository import (
    SqlAlchemyRefreshTokenRepository,
)
from auth.presentation.rate_limit import get_rate_limiter
from core.database import get_session
from core.email import EMAIL_TASK
from core.settings import Settings
from infrastructure.tasks.email import acknowledge_reset_delivery, issue_password_reset
from main import create_app
from users.infrastructure.models import UsersModel

TEST_JWT_SECRET = "auth-test-secret-not-used-by-development-or-production-0123456789"
TEST_PASSWORD = "ValidPass1"


async def authenticated_headers(
    session: AsyncSession, settings: Settings, user: UsersModel
) -> dict[str, str]:
    family_id = str(uuid4())
    await SqlAlchemyRefreshTokenRepository(session).create(
        user.id,
        OpaqueRefreshTokenService().generate().token_hash,
        family_id,
        str(uuid4()),
        datetime.now(UTC) + timedelta(days=1),
    )
    await session.commit()
    token = JwtTokenService(settings).issue_access(user.id, family_id)
    return {"Authorization": f"Bearer {token}"}


class RecordingPasswordResetEmailSender:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    async def send_password_reset(self, email: str, reset_url: str) -> None:
        self.messages.append((email, reset_url))


@pytest.fixture
def auth_settings() -> Settings:
    """Use inexpensive password hashing and a test-only JWT secret."""
    hasher = Argon2PasswordHasher(time_cost=1, memory_cost=8 * 1024, parallelism=1)
    return Settings(
        environment="test",
        jwt_secret_key=SecretStr(TEST_JWT_SECRET),
        jwt_issuer="auth-test-suite",
        access_token_ttl_minutes=1,
        refresh_token_ttl_days=1,
        password_reset_token_ttl_minutes=15,
        argon2_time_cost=1,
        argon2_memory_cost=8 * 1024,
        argon2_parallelism=1,
        dummy_password_hash=hasher.hash("dummy-password-for-auth-tests"),
        password_reset_url="https://example.test/reset-password",
    )


@pytest.fixture
def reset_email_sender() -> RecordingPasswordResetEmailSender:
    return RecordingPasswordResetEmailSender()


@pytest.fixture
def auth_app(
    session: AsyncSession,
    auth_settings: Settings,
) -> FastAPI:
    """Wire the application to the migrated test database."""
    app: FastAPI = create_app(auth_settings)
    app.state.task_dispatcher = AsyncMock()

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(
            session.bind, expire_on_commit=False
        ) as request_session:
            yield request_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_rate_limiter] = unlimited_rate_limiter
    return app


class UnlimitedRateLimiter:
    async def consume(self, key: str, limit: int, window: int) -> int:
        return 0


def unlimited_rate_limiter() -> UnlimitedRateLimiter:
    return UnlimitedRateLimiter()


@pytest.fixture
async def client(
    auth_app: FastAPI,
    reset_email_sender: RecordingPasswordResetEmailSender,
    session: AsyncSession,
    auth_settings: Settings,
) -> AsyncIterator[AsyncClient]:
    async def dispatch(name: str, **payload: str | int) -> str:
        assert name == EMAIL_TASK
        if payload["kind"] == "password_reset":
            assert payload.keys() == {"kind", "user_id", "request_id"}
            delivery = await issue_password_reset(
                session,
                auth_settings,
                int(payload["user_id"]),
                UUID(str(payload["request_id"])),
            )
            assert delivery is not None
            email, context = delivery
            await reset_email_sender.send_password_reset(email, context.url)
            await acknowledge_reset_delivery(
                session, int(payload["user_id"]), UUID(str(payload["request_id"]))
            )
        return "test-task"

    auth_app.state.task_dispatcher.dispatch.side_effect = dispatch

    async with AsyncClient(
        transport=ASGITransport(app=auth_app),
        base_url="http://test",
    ) as async_client:
        yield async_client


@pytest.fixture
def make_user(
    session: AsyncSession,
    auth_settings: Settings,
) -> Callable[..., Awaitable[UsersModel]]:
    """Create persisted users with valid email/password defaults."""

    async def create_user(
        email: str = "anna@example.com",
        password: str = TEST_PASSWORD,
        *,
        hashed_password: str | None = None,
    ) -> UsersModel:
        hasher = Argon2PasswordHasher(
            time_cost=auth_settings.argon2_time_cost,
            memory_cost=auth_settings.argon2_memory_cost,
            parallelism=auth_settings.argon2_parallelism,
        )
        stored_hash = hashed_password or await hasher.hash_in_thread(password)
        user = UsersModel(
            email=email,
            hashed_password=stored_hash,
            role="user",
        )
        session.add(user)
        await session.commit()
        return user

    return create_user


@pytest.fixture
def frozen_time(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    """Freeze JWT and auth clocks so expiration boundaries are deterministic."""
    current_time = datetime(2030, 1, 1, tzinfo=UTC)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            if tz is None:
                return cls.fromtimestamp(current_time.timestamp(), UTC).replace(
                    tzinfo=None
                )
            return cls.fromtimestamp(current_time.timestamp(), tz)

    monkeypatch.setattr("auth.infrastructure.jwt_service.datetime", FrozenDateTime)
    monkeypatch.setattr(jwt.api_jwt, "datetime", FrozenDateTime)
    monkeypatch.setattr("auth.use_cases.login_user.datetime", FrozenDateTime)
    monkeypatch.setattr("auth.use_cases.refresh_session.datetime", FrozenDateTime)
    monkeypatch.setattr(
        "auth.use_cases.request_password_reset.datetime",
        FrozenDateTime,
    )
    monkeypatch.setattr("auth.use_cases.reset_password.datetime", FrozenDateTime)
    monkeypatch.setattr(
        "infrastructure.tasks.email.utc_now", lambda: FrozenDateTime.now(UTC)
    )

    def set_time(value: datetime) -> None:
        nonlocal current_time
        current_time = value.astimezone(UTC)

    return set_time
