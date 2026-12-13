from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.cache import PREFIX, Cache
from core.database import get_session
from core.dates import utc_now
from core.http_pagination import Cursor, PageLimit
from core.pagination import encode_cursor
from core.settings import Settings, get_settings
from infrastructure.redis.cache import get_cache
from mood.domain.log import InvalidMoodPeriod, MoodLogNotFound
from mood.infrastructure.repositories import SqlAlchemyMoodRepository
from mood.presentation.schemas import (
    CreateMoodLog,
    MoodAggregateResponse,
    MoodPage,
    MoodResponse,
)
from mood.use_cases.aggregate import AggregateMood
from mood.use_cases.mood import TrackMood
from users.domain.entities.user import User
from users.presentation.dependencies import get_current_user

router = APIRouter(prefix="/mood", tags=["Mood"])

Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentTime = Annotated[datetime, Depends(utc_now)]
MoodLogId = Annotated[int, Path(ge=1, le=2**31 - 1)]


class MoodDayTotals(BaseModel):
    sum: int
    count: int


@router.get("/timeline")
async def mood_timeline(
    start_date: date, end_date: date, user: CurrentUser, session: Session
) -> dict[date, MoodDayTotals]:
    try:
        AggregateMood.validate_period(start_date, end_date)
    except InvalidMoodPeriod as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = await SqlAlchemyMoodRepository(session).sum_by_day(
        user.id, start_date, end_date
    )
    return {day: MoodDayTotals(sum=total, count=count) for day, total, count in data}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_mood(
    body: CreateMoodLog, user: CurrentUser, session: Session, now: CurrentTime
) -> MoodResponse:
    log = await TrackMood(SqlAlchemyMoodRepository(session)).create(
        user.id, user.timezone, body.score, now, commit=session.commit
    )
    return MoodResponse.model_validate(log)


@router.get("")
async def list_mood(
    user: CurrentUser,
    session: Session,
    before: Cursor,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    limit: PageLimit = 20,
) -> MoodPage:
    try:
        logs, next_key = await TrackMood(SqlAlchemyMoodRepository(session)).list(
            user.id, limit, before, start_date, end_date
        )
    except InvalidMoodPeriod as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return MoodPage(
        items=[MoodResponse.model_validate(log) for log in logs],
        next_cursor=encode_cursor(next_key) if next_key is not None else None,
    )


@router.get("/aggregate")
async def aggregate_mood(
    start_date: date,
    end_date: date,
    user: CurrentUser,
    session: Session,
    cache: Annotated[Cache, Depends(get_cache)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MoodAggregateResponse:
    use_case = AggregateMood(SqlAlchemyMoodRepository(session))
    try:
        use_case.validate_period(start_date, end_date)
    except InvalidMoodPeriod as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    async def load() -> MoodAggregateResponse:
        aggregate = await use_case.execute(user.id, start_date, end_date)
        return MoodAggregateResponse.model_validate(aggregate)

    version = user.mood_cache_version
    if version is None:
        return await load()
    await session.rollback()
    return await cache.get_or_load(
        f"{PREFIX}:user:{user.id}:mood:{version.hex}:{start_date}:{end_date}",
        load,
        settings.cache_mood_ttl_seconds,
        kind="mood_aggregate",
        model=MoodAggregateResponse,
    )


@router.patch("/{log_id}")
async def update_mood(
    log_id: MoodLogId, body: CreateMoodLog, user: CurrentUser, session: Session
) -> MoodResponse:
    try:
        log = await TrackMood(SqlAlchemyMoodRepository(session)).update(
            user.id, log_id, body.score
        )
    except MoodLogNotFound as exc:
        raise HTTPException(status_code=404, detail="Mood log not found") from exc
    result = MoodResponse.model_validate(log)
    await session.commit()
    return result


@router.delete("/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mood(log_id: MoodLogId, user: CurrentUser, session: Session) -> None:
    try:
        await TrackMood(SqlAlchemyMoodRepository(session)).delete(user.id, log_id)
    except MoodLogNotFound as exc:
        raise HTTPException(status_code=404, detail="Mood log not found") from exc
    await session.commit()
