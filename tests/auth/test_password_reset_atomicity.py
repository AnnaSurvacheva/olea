"""The password, token consumption and session revocation form one transaction."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.models import PasswordResetTokenModel
from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.infrastructure.password_reset_token_service import (
    OpaquePasswordResetTokenService,
)
from auth.infrastructure.repositories.password_reset_token_repository import (
    SqlAlchemyPasswordResetTokenRepository,
)
from auth.infrastructure.repositories.refresh_token_repository import (
    SqlAlchemyRefreshTokenRepository,
)
from auth.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from auth.use_cases.reset_password import ConfirmPasswordReset
from core.settings import Settings
from tests.auth.conftest import RecordingPasswordResetEmailSender
from users.infrastructure.models import UsersModel
from users.infrastructure.repositories.user_repository import SqlAlchemyUserRepository


@pytest.mark.integration
async def test_reset_rolls_back_password_and_consumption_if_revocation_fails(
    session: AsyncSession, make_user, auth_settings: Settings
) -> None:
    class FailingRevocations(SqlAlchemyRefreshTokenRepository):
        async def revoke_user(self, user_id: int) -> int:
            raise RuntimeError("revocation failed")

    user = await make_user()
    user_id = user.id
    old_hash = user.hashed_password
    token_service = OpaquePasswordResetTokenService()
    generated = token_service.generate()
    session.add(
        PasswordResetTokenModel(
            user_id=user_id,
            token_hash=generated.token_hash,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
    )
    await session.commit()
    use_case = ConfirmPasswordReset(
        user_repository=SqlAlchemyUserRepository(session),
        token_repository=SqlAlchemyPasswordResetTokenRepository(session),
        token_service=token_service,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost=8192, parallelism=1
        ),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        refresh_token_repository=FailingRevocations(session),
    )

    with pytest.raises(RuntimeError, match="revocation failed"):
        await use_case.execute(generated.plain_token, "NewSecurePass2")

    stored_hash = await session.scalar(
        select(UsersModel.hashed_password).where(UsersModel.id == user_id)
    )
    token = await session.scalar(
        select(PasswordResetTokenModel).where(
            PasswordResetTokenModel.token_hash == generated.token_hash
        )
    )
    assert stored_hash == old_hash
    assert token is not None and token.consumed_at is None

    use_case.refresh_token_repository = SqlAlchemyRefreshTokenRepository(session)
    await use_case.execute(generated.plain_token, "NewSecurePass2")
    await session.refresh(token)
    assert token.consumed_at is not None
    assert (
        await session.scalar(
            select(UsersModel.hashed_password).where(UsersModel.id == user_id)
        )
        != old_hash
    )


@pytest.mark.integration
async def test_reset_token_expiring_during_hashing_leaves_password_unchanged(
    client: AsyncClient,
    session: AsyncSession,
    make_user,
    reset_email_sender: RecordingPasswordResetEmailSender,
    auth_settings: Settings,
    frozen_time: Callable[[datetime], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_at = datetime(2030, 1, 1, tzinfo=UTC)
    frozen_time(requested_at)
    user = await make_user()
    user_id = user.id
    old_hash = user.hashed_password
    request = await client.post(
        "/auth/password-reset/request", json={"email": user.email}
    )
    assert request.status_code == 202
    token = parse_qs(urlsplit(reset_email_sender.messages[0][1]).query)["token"][0]
    expires_at = requested_at + timedelta(
        minutes=auth_settings.password_reset_token_ttl_minutes
    )
    frozen_time(expires_at - timedelta(seconds=1))
    original_hash = Argon2PasswordHasher.hash_in_thread
    hash_completed = False

    async def hash_and_advance(hasher: Argon2PasswordHasher, password: str) -> str:
        nonlocal hash_completed
        result = await original_hash(hasher, password)
        hash_completed = True
        frozen_time(expires_at)
        return result

    monkeypatch.setattr(Argon2PasswordHasher, "hash_in_thread", hash_and_advance)
    response = await client.post(
        "/auth/password-reset/confirm",
        json={"token": token, "new_password": "NewSecurePass2"},
    )
    assert hash_completed
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid password reset token"}
    assert (
        await session.scalar(
            select(UsersModel.hashed_password).where(UsersModel.id == user_id)
        )
        == old_hash
    )
    record = await session.scalar(
        select(PasswordResetTokenModel).where(
            PasswordResetTokenModel.user_id == user_id
        )
    )
    assert record is not None and record.consumed_at is None
