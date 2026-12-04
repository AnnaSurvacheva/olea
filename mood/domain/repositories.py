from datetime import date, datetime
from typing import Protocol

from core.pagination import PageKey
from mood.domain.log import MoodLog


class MoodRepository(Protocol):
    async def create(
        self, user_id: int, score: int, day: date, now: datetime
    ) -> MoodLog: ...

    async def list(
        self,
        user_id: int,
        limit: int,
        before: PageKey | None,
        start: date | None,
        end: date | None,
    ) -> list[MoodLog]: ...
