from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from core.localization import Locale

QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)
]


QuestionTranslations = Annotated[dict[Locale, QuestionText], Field(max_length=50)]


class QuestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(
        ...,
        min_length=5,
        max_length=300,
    )
    for_day: date
    translations: QuestionTranslations = Field(default_factory=dict)


class QuestionResponse(BaseModel):
    id: int
    question: str = Field(max_length=300)
    for_day: date
    translations: QuestionTranslations = Field(default_factory=dict)

    model_config = ConfigDict(from_attributes=True)
