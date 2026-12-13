"""Pydantic schemas for the users API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from core.localization import DEFAULT_LOCALE, Locale


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str = Field(max_length=254)
    display_name: str | None = Field(max_length=100)
    timezone: str = Field(max_length=64)
    created_at: datetime
    locale: Locale = DEFAULT_LOCALE


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    locale: Locale = DEFAULT_LOCALE
