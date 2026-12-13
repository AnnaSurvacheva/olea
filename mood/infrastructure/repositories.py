from datetime import date, datetime

from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.pagination import PageKey
from mood.domain.log import MoodLog
from mood.infrastructure.models import MoodLogModel
from users.domain.exceptions import UserNotFound
from users.infrastructure.models import UsersModel


def to_mood(row: MoodLogModel) -> MoodLog:
    return MoodLog(row.id, row.user_id, row.score, row.day, row.created_at)


class SqlAlchemyMoodRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self, user_id: int, score: int, day: date, now: datetime
    ) -> MoodLog:
        # Acquire the owner lock before inserting a child row, as delete does.
        if not await self._advance_version(user_id):
            raise UserNotFound(user_id)
        row = MoodLogModel(user_id=user_id, score=score, day=day, created_at=now)
        self.session.add(row)
        await self.session.flush()
        return to_mood(row)

    async def _advance_version(self, user_id: int) -> bool:
        updated = await self.session.scalar(
            update(UsersModel)
            .where(UsersModel.id == user_id)
            .values(mood_cache_version=func.gen_random_uuid())
            .returning(UsersModel.id)
        )
        return updated is not None

    async def _lock_owner(self, user_id: int) -> bool:
        # Account deletion locks the parent before cascading to mood rows.
        # Mutations use the same lock order to avoid a deadlock.
        owner = await self.session.scalar(
            select(UsersModel.id)
            .where(UsersModel.id == user_id)
            .with_for_update(key_share=True)
        )
        return owner is not None

    async def update(self, user_id: int, log_id: int, score: int) -> MoodLog | None:
        if not await self._lock_owner(user_id):
            return None
        row = await self.session.scalar(
            update(MoodLogModel)
            .where(MoodLogModel.id == log_id, MoodLogModel.user_id == user_id)
            .values(score=score)
            .returning(MoodLogModel)
        )
        if row is None:
            return None
        await self._advance_version(user_id)
        return to_mood(row)

    async def delete(self, user_id: int, log_id: int) -> bool:
        if not await self._lock_owner(user_id):
            return False
        deleted = await self.session.scalar(
            delete(MoodLogModel)
            .where(MoodLogModel.id == log_id, MoodLogModel.user_id == user_id)
            .returning(MoodLogModel.id)
        )
        if deleted is None:
            return False
        await self._advance_version(user_id)
        return True

    async def count_scores(
        self, user_id: int, start: date, end: date
    ) -> dict[int, int]:
        rows = await self.session.execute(
            select(MoodLogModel.score, func.count())
            .where(
                MoodLogModel.user_id == user_id, MoodLogModel.day.between(start, end)
            )
            .group_by(MoodLogModel.score)
        )
        return {score: count for score, count in rows}

    async def sum_by_day(
        self, user_id: int, start: date, end: date
    ) -> list[tuple[date, int, int]]:
        rows = await self.session.execute(
            select(MoodLogModel.day, func.sum(MoodLogModel.score), func.count())
            .where(
                MoodLogModel.user_id == user_id, MoodLogModel.day.between(start, end)
            )
            .group_by(MoodLogModel.day)
        )
        return [(day, total, count) for day, total, count in rows]

    async def list(
        self,
        user_id: int,
        limit: int,
        before: PageKey | None,
        start: date | None,
        end: date | None,
    ) -> list[MoodLog]:
        query = select(
            MoodLogModel.id,
            MoodLogModel.score,
            MoodLogModel.day,
            MoodLogModel.created_at,
        ).where(MoodLogModel.user_id == user_id)
        if start is not None:
            query = query.where(MoodLogModel.day >= start)
        if end is not None:
            query = query.where(MoodLogModel.day <= end)
        if before is not None:
            query = query.where(
                tuple_(MoodLogModel.created_at, MoodLogModel.id) < before
            )
        rows = await self.session.execute(
            query.order_by(
                MoodLogModel.created_at.desc(), MoodLogModel.id.desc()
            ).limit(limit)
        )
        return [
            MoodLog(row.id, user_id, row.score, row.day, row.created_at) for row in rows
        ]
