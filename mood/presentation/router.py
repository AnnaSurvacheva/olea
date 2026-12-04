from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.dates import utc_now
from core.http_pagination import Cursor, PageLimit
from core.pagination import encode_cursor
from mood.domain.log import InvalidMoodPeriod
from mood.infrastructure.repositories import SqlAlchemyMoodRepository
from mood.presentation.schemas import CreateMoodLog, MoodPage, MoodResponse
from mood.use_cases.mood import TrackMood
from users.domain.entities.user import User
from users.presentation.dependencies import get_current_user

router = APIRouter(prefix="/mood", tags=["Mood"])

Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentTime = Annotated[datetime, Depends(utc_now)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_mood(
    body: CreateMoodLog, user: CurrentUser, session: Session, now: CurrentTime
) -> MoodResponse:
    log = await TrackMood(SqlAlchemyMoodRepository(session)).create(
        user.id, user.timezone, body.score, now
    )
    result = MoodResponse.model_validate(log)
    await session.commit()
    return result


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
