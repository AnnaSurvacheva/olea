from datetime import datetime
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from core.pagination import MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from entries.domain.entry import MAX_ENTRY_LENGTH

EntryText = Annotated[str, Field(min_length=1, max_length=MAX_ENTRY_LENGTH)]


class WriteEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: EntryText = Field(repr=False)

    @field_validator("text")
    @classmethod
    def validate_text(cls, text: str) -> str:
        if not text.strip() or "\x00" in text:
            raise ValueError(
                "Entry text must contain visible text and no null characters"
            )
        return text


class EntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question_id: int
    text: EntryText = Field(repr=False)
    created_at: datetime
    updated_at: datetime


class CreateEntryRequest(WriteEntry):
    expected_question_id: int | None = Field(default=None, ge=1, le=2**31 - 1)


class UpdateEntryRequest(WriteEntry):
    expected_updated_at: AwareDatetime | None = None


class EntryPage(BaseModel):
    items: list[EntryResponse] = Field(max_length=MAX_PAGE_SIZE)
    next_cursor: str | None = Field(max_length=MAX_CURSOR_LENGTH)
