from dataclasses import dataclass
from datetime import date, datetime

from core.pagination import PageKey

MIN_MOOD = 1
MAX_MOOD = 5


@dataclass(frozen=True)
class MoodLog:
    id: int
    user_id: int
    score: int
    day: date
    created_at: datetime

    @property
    def page_key(self) -> PageKey:
        return PageKey(self.created_at, self.id)


class InvalidMoodPeriod(ValueError):
    pass


class MoodLogNotFound(Exception):
    pass
