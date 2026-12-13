from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.telegram import (
    InvalidTelegramData,
    TelegramIdentity,
    verify_telegram_data,
)
from auth.infrastructure.repositories.refresh_token_repository import (
    SqlAlchemyRefreshTokenRepository,
)
from auth.infrastructure.repositories.telegram_repository import (
    SqlAlchemyTelegramRepository,
)
from auth.presentation.dependencies import get_login_user
from auth.presentation.reauthentication import PasswordConfirmation, Reauthenticate
from auth.presentation.schemas.token_response import TokenResponse
from auth.use_cases.login_user import LoginUser
from core.database import get_session
from core.dates import utc_now
from core.http_exceptions import ERROR_CODE_HEADER
from core.settings import Settings, get_settings
from users.presentation.dependencies import get_current_user_id

router = APIRouter(prefix="/telegram")
Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUserId = Annotated[int, Depends(get_current_user_id)]
Configuration = Annotated[Settings, Depends(get_settings)]


class TelegramRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    init_data: SecretStr = Field(min_length=1, max_length=8192)


class TelegramStatus(BaseModel):
    linked: bool
    available: bool


class TelegramLinkRequest(PasswordConfirmation):
    init_data: SecretStr = Field(min_length=1, max_length=8192)


def bot_token(settings: Settings) -> str:
    return (
        settings.telegram_bot_token.get_secret_value()
        if settings.telegram_bot_token
        else ""
    )


def authenticated_telegram_user(
    body: TelegramRequest,
    settings: Configuration,
    now: Annotated[datetime, Depends(utc_now)],
) -> TelegramIdentity:
    return verify_launch(body.init_data, settings, now)


def verify_launch(
    init_data: SecretStr, settings: Settings, now: datetime
) -> TelegramIdentity:
    token = bot_token(settings)
    if not token:
        raise HTTPException(status_code=503, detail="Telegram sign-in is unavailable")
    try:
        return verify_telegram_data(
            init_data.get_secret_value(),
            token,
            now,
            settings.telegram_init_data_max_age_seconds,
        )
    except InvalidTelegramData as exc:
        raise HTTPException(
            status_code=400, detail="Reopen Olea in Telegram to get a fresh sign-in."
        ) from exc


VerifiedTelegram = Annotated[TelegramIdentity, Depends(authenticated_telegram_user)]


def consumed_launch() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail="This Telegram launch was already used. Reopen Olea in Telegram.",
        headers={ERROR_CODE_HEADER: "telegram_launch_consumed"},
    )


@router.get("/link")
async def link_status(
    user_id: CurrentUserId, session: Session, settings: Configuration
) -> TelegramStatus:
    linked = await SqlAlchemyTelegramRepository(session).linked_identity(user_id)
    return TelegramStatus(
        linked=linked is not None, available=bool(bot_token(settings))
    )


@router.post("/link")
async def connect_telegram(
    body: TelegramLinkRequest,
    user_id: CurrentUserId,
    session: Session,
    settings: Configuration,
    now: Annotated[datetime, Depends(utc_now)],
    reauthenticate: Reauthenticate,
) -> TelegramStatus:
    identity = verify_launch(body.init_data, settings, now)
    await reauthenticate(body.password)
    repository = SqlAlchemyTelegramRepository(session)
    created = await repository.connect(user_id, identity.user_id)
    if not created and await repository.linked_identity(user_id) != identity.user_id:
        raise HTTPException(
            status_code=409,
            detail="One of these accounts already has a Telegram connection.",
        )
    if created and not await repository.consume_launch(identity):
        raise consumed_launch()
    await session.commit()
    return TelegramStatus(linked=True, available=True)


@router.delete("/link")
async def disconnect_telegram(
    user_id: CurrentUserId,
    session: Session,
    settings: Configuration,
    body: PasswordConfirmation,
    reauthenticate: Reauthenticate,
) -> TelegramStatus:
    await reauthenticate(body.password)
    await SqlAlchemyTelegramRepository(session).disconnect(user_id)
    await SqlAlchemyRefreshTokenRepository(session).revoke_telegram_sessions(user_id)
    await session.commit()
    return TelegramStatus(linked=False, available=bool(bot_token(settings)))


@router.post("/login")
async def telegram_login(
    identity: VerifiedTelegram,
    session: Session,
    login: Annotated[LoginUser, Depends(get_login_user)],
) -> TokenResponse:
    repository = SqlAlchemyTelegramRepository(session)
    account = await repository.locked_account(identity.user_id)
    if account is None:
        raise HTTPException(
            status_code=404, detail="Connect Telegram after signing in with email."
        )

    # Legacy links may have consumed launches before digests were recorded.
    if (
        account.last_auth_date is not None
        and identity.auth_date <= account.last_auth_date
    ):
        raise consumed_launch()
    if not await repository.consume_launch(identity):
        raise consumed_launch()
    result = await login.issue_session(account.user_id, telegram_session=True)
    return TokenResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
    )
