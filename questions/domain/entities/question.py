from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class Question:
    question: str
    created_at: datetime
    for_day: date
    id: int
    translations: dict[str, str] = field(default_factory=dict)

    def text_for(self, locale: str) -> str:
        return self.translations.get(locale) or self.question
