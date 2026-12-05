from collections.abc import Awaitable, Callable
from datetime import date, datetime

from core.dates import local_day
from core.pagination import PageKey
from mood.domain.log import InvalidMoodPeriod, MoodLog, MoodLogNotFound
from mood.domain.repositories import MoodRepository
from observability.metrics import MOOD_LOGS_CREATED


class TrackMood:
    def __init__(self, repository: MoodRepository) -> None:
        self.repository = repository

    async def create(
        self,
        user_id: int,
        timezone: str,
        score: int,
        now: datetime,
        *,
        commit: Callable[[], Awaitable[None]],
    ) -> MoodLog:
        log = await self.repository.create(
            user_id, score, local_day(now, timezone), now
        )
        await commit()
        MOOD_LOGS_CREATED.inc()
        return log

    async def update(self, user_id: int, log_id: int, score: int) -> MoodLog:
        log = await self.repository.update(user_id, log_id, score)
        if log is None:
            raise MoodLogNotFound
        return log

    async def delete(self, user_id: int, log_id: int) -> None:
        if not await self.repository.delete(user_id, log_id):
            raise MoodLogNotFound

    async def list(
        self,
        user_id: int,
        limit: int,
        before: PageKey | None,
        start: date | None,
        end: date | None,
    ) -> tuple[list[MoodLog], PageKey | None]:
        if start is not None and end is not None and start > end:
            raise InvalidMoodPeriod("start_date must be on or before end_date")
        results = await self.repository.list(user_id, limit + 1, before, start, end)
        items = results[:limit]
        return items, items[-1].page_key if len(results) > limit else None
