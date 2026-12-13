from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.entities.access_session import AccessSession
from auth.domain.password import MAX_PASSWORD_LENGTH
from auth.domain.ports import PasswordHasher
from auth.presentation.dependencies import get_password_hasher
from auth.presentation.rate_limit import (
    RateSettings,
    SharedLimiter,
    client_ip,
    enforce_quota,
)
from core.database import get_session
from core.http_exceptions import ERROR_CODE_HEADER, unauthorized_credentials
from users.infrastructure.repositories.user_repository import SqlAlchemyUserRepository
from users.presentation.dependencies import get_access_session


class PasswordConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


def get_reauthentication(
    request: Request,
    access: Annotated[AccessSession, Depends(get_access_session)],
    session: Annotated[AsyncSession, Depends(get_session)],
    hasher: Annotated[PasswordHasher, Depends(get_password_hasher)],
    settings: RateSettings,
    limiter: SharedLimiter,
) -> Callable[[SecretStr], Awaitable[None]]:
    async def verify(password: SecretStr) -> None:
        await enforce_quota(settings, limiter, "reauth_ip", client_ip(request), 20, 300)
        await enforce_quota(
            settings, limiter, "reauth_account", str(access.user_id), 8, 300
        )
        repository = SqlAlchemyUserRepository(session)
        password_hash = await repository.get_password_hash(access.user_id)
        await session.rollback()
        verified = await hasher.verify_in_thread(
            password.get_secret_value(), password_hash or settings.dummy_password_hash
        )
        if not verified or password_hash is None:
            raise HTTPException(
                status_code=403,
                detail="Incorrect account password.",
                headers={ERROR_CODE_HEADER: "incorrect_account_password"},
            )
        if not await repository.lock_current_password(access.user_id, password_hash):
            raise unauthorized_credentials()
        if await repository.get_for_access_session(access) is None:
            raise unauthorized_credentials()

    return verify


Reauthenticate = Annotated[
    Callable[[SecretStr], Awaitable[None]], Depends(get_reauthentication)
]
