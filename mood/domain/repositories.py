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

    async def update(self, user_id: int, log_id: int, score: int) -> MoodLog | None: ...

    async def delete(self, user_id: int, log_id: int) -> bool: ...

    async def count_scores(
        self, user_id: int, start: date, end: date
    ) -> dict[int, int]: ...
