"""The password, token consumption and session revocation form one transaction."""

from datetime import UTC, datetime, timedelta

import pytest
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
