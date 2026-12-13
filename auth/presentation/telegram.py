from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.telegram import (
    InvalidTelegramData,
    TelegramIdentity,
    verify_telegram_data,
)
from auth.infrastructure.models import TelegramAccountModel
from auth.presentation.dependencies import get_login_user
from auth.presentation.reauthentication import PasswordConfirmation, Reauthenticate
from auth.presentation.schemas.token_response import TokenResponse
from auth.use_cases.login_user import LoginUser
from core.database import get_session
from core.dates import utc_now
from core.settings import Settings, get_settings
from users.infrastructure.models import UsersModel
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


@router.get("/link")
async def link_status(
    user_id: CurrentUserId, session: Session, settings: Configuration
) -> TelegramStatus:
    linked = await session.scalar(
        select(TelegramAccountModel.telegram_user_id).where(
            TelegramAccountModel.user_id == user_id
        )
    )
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
    await session.execute(
        insert(TelegramAccountModel)
        .values(
            telegram_user_id=identity.user_id,
            user_id=user_id,
            last_auth_date=identity.auth_date,
        )
        .on_conflict_do_nothing()
    )
    linked_id = await session.scalar(
        select(TelegramAccountModel.telegram_user_id).where(
            TelegramAccountModel.user_id == user_id
        )
    )
    if linked_id != identity.user_id:
        raise HTTPException(
            status_code=409,
            detail="One of these accounts already has a Telegram connection.",
        )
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
    await session.execute(
        delete(TelegramAccountModel).where(TelegramAccountModel.user_id == user_id)
    )
    await session.commit()
    return TelegramStatus(linked=False, available=bool(bot_token(settings)))


@router.post("/login")
async def telegram_login(
    identity: VerifiedTelegram,
    session: Session,
    login: Annotated[LoginUser, Depends(get_login_user)],
) -> TokenResponse:
    # Lock the account before the link and refresh token, just as password reset does.
    account_id = await session.scalar(
        select(UsersModel.id)
        .join(TelegramAccountModel, TelegramAccountModel.user_id == UsersModel.id)
        .where(TelegramAccountModel.telegram_user_id == identity.user_id)
        .with_for_update(of=UsersModel, key_share=True)
    )
    if account_id is None:
        raise HTTPException(
            status_code=404, detail="Connect Telegram after signing in with email."
        )

    consumed = await session.scalar(
        update(TelegramAccountModel)
        .where(
            TelegramAccountModel.telegram_user_id == identity.user_id,
            TelegramAccountModel.user_id == account_id,
            or_(
                TelegramAccountModel.last_auth_date.is_(None),
                TelegramAccountModel.last_auth_date < identity.auth_date,
            ),
        )
        .values(last_auth_date=identity.auth_date)
        .returning(TelegramAccountModel.user_id)
    )
    if consumed is None:
        existing = await session.scalar(
            select(TelegramAccountModel.user_id).where(
                TelegramAccountModel.telegram_user_id == identity.user_id,
                TelegramAccountModel.user_id == account_id,
            )
        )
        if existing is None:
            raise HTTPException(
                status_code=404, detail="Connect Telegram after signing in with email."
            )
        raise HTTPException(
            status_code=409,
            detail="This Telegram launch was already used. Reopen Olea in Telegram.",
        )
    result = await login.issue_session(account_id)
    return TokenResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
    )
