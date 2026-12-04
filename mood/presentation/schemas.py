from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from core.pagination import MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from mood.domain.log import MAX_MOOD, MIN_MOOD

MoodScore = Annotated[int, Field(strict=True, ge=MIN_MOOD, le=MAX_MOOD)]


class CreateMoodLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: MoodScore


class MoodResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    score: MoodScore
    day: date
    created_at: datetime


class MoodPage(BaseModel):
    items: list[MoodResponse] = Field(max_length=MAX_PAGE_SIZE)
    next_cursor: str | None = Field(max_length=MAX_CURSOR_LENGTH)
