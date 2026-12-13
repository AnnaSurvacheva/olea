import re
from datetime import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.settings import Settings, get_settings
from notifications.domain import (
    DeviceAlreadyRegistered,
    DeviceRegistration,
    Platform,
    PushEnvironment,
    PushTarget,
)
from notifications.repository import (
    NotificationPreferences,
    SqlAlchemyDeviceRepository,
    SqlAlchemyNotificationPreferences,
)
from notifications.use_cases import RegisterDevice
from users.presentation.dependencies import get_current_user_id

router = APIRouter(tags=["Notifications"])
CurrentUserId = Annotated[int, Depends(get_current_user_id)]
Session = Annotated[AsyncSession, Depends(get_session)]
_TOKEN = re.compile(r"(?:[0-9a-fA-F]{2}){1,256}")
LocalTime = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


class RegisterDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr
    platform: Platform
    environment: PushEnvironment


class UpdateNotificationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool = True
    reminder_time: LocalTime | None = None


class NotificationSettingsResponse(BaseModel):
    enabled: bool
    reminder_time: str
    uses_default_time: bool


def canonical_token(value: str) -> str:
    if not _TOKEN.fullmatch(value):
        raise HTTPException(status_code=422, detail="Invalid device token format")
    return value.lower()


@router.post(
    "/devices",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Device is already registered to another account"}},
)
async def register_device(
    body: RegisterDeviceRequest, user_id: CurrentUserId, session: Session
) -> DeviceRegistration:
    target = PushTarget(
        canonical_token(body.token.get_secret_value()), body.platform, body.environment
    )
    try:
        return await RegisterDevice(SqlAlchemyDeviceRepository(session)).execute(
            user_id, target
        )
    except DeviceAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Device is already registered"
        ) from None


@router.delete("/devices/{token}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_device(token: str, user_id: CurrentUserId, session: Session) -> None:
    await SqlAlchemyDeviceRepository(session).remove(user_id, canonical_token(token))


def settings_response(
    preferences: NotificationPreferences, settings: Settings
) -> NotificationSettingsResponse:
    effective_time = preferences.reminder_time or time(settings.reminder_default_hour)
    return NotificationSettingsResponse(
        enabled=preferences.enabled,
        reminder_time=effective_time.strftime("%H:%M"),
        uses_default_time=preferences.reminder_time is None,
    )


@router.get("/users/me/notification-settings")
async def read_settings(
    user_id: CurrentUserId,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> NotificationSettingsResponse:
    preferences = await SqlAlchemyNotificationPreferences(session).get(user_id)
    return settings_response(preferences, settings)


@router.patch("/users/me/notification-settings")
async def change_settings(
    body: UpdateNotificationSettings,
    user_id: CurrentUserId,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> NotificationSettingsResponse:
    updates: dict[str, bool | time | None] = {}
    if "enabled" in body.model_fields_set:
        updates["notifications_enabled"] = body.enabled
    if "reminder_time" in body.model_fields_set:
        updates["reminder_time"] = (
            time.fromisoformat(body.reminder_time) if body.reminder_time else None
        )
    preferences = await SqlAlchemyNotificationPreferences(session).change(
        user_id, updates
    )
    return settings_response(preferences, settings)
