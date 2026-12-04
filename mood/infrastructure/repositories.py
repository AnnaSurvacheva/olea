from datetime import date, datetime

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from core.pagination import PageKey
from mood.domain.log import MoodLog
from mood.infrastructure.models import MoodLogModel


def to_mood(row: MoodLogModel) -> MoodLog:
    return MoodLog(row.id, row.user_id, row.score, row.day, row.created_at)


class SqlAlchemyMoodRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self, user_id: int, score: int, day: date, now: datetime
    ) -> MoodLog:
        row = MoodLogModel(user_id=user_id, score=score, day=day, created_at=now)
        self.session.add(row)
        await self.session.flush()
        return to_mood(row)

    async def list(
        self,
        user_id: int,
        limit: int,
        before: PageKey | None,
        start: date | None,
        end: date | None,
    ) -> list[MoodLog]:
        query = select(MoodLogModel).where(MoodLogModel.user_id == user_id)
        if start is not None:
            query = query.where(MoodLogModel.day >= start)
        if end is not None:
            query = query.where(MoodLogModel.day <= end)
        if before is not None:
            query = query.where(
                tuple_(MoodLogModel.created_at, MoodLogModel.id) < before
            )
        rows = await self.session.scalars(
            query.order_by(
                MoodLogModel.created_at.desc(), MoodLogModel.id.desc()
            ).limit(limit)
        )
        return [to_mood(row) for row in rows]
