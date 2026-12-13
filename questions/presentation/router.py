from datetime import UTC, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.cache import PREFIX, Cache
from core.database import get_session
from core.dates import local_day, utc_now
from core.settings import Settings, get_settings
from infrastructure.redis.cache import get_cache
from questions.domain.exceptions import QuestionDateAlreadyTaken
from questions.infrastructure.repositories.question_repository import (
    SqlAlchemyQuestionRepository,
)
from questions.presentation.schemas.question import QuestionCreate, QuestionResponse
from questions.use_cases.create_question import CreateQuestionUseCase
from questions.use_cases.get_question_of_day import (
    GetQuestionOfDay,
    NoQuestionScheduled,
)
from questions.use_cases.list_questions import ListQuestionsUseCase
from users.domain.entities.user import User
from users.presentation.dependencies import (
    get_current_admin,
    get_current_user,
)

router = APIRouter(prefix="/questions", tags=["Questions"])

CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentAdmin = Annotated[User, Depends(get_current_admin)]


@router.post("/create/", response_model=QuestionResponse)
async def create_question(
    question: QuestionCreate,
    admin: CurrentAdmin,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> QuestionResponse:
    repository = SqlAlchemyQuestionRepository(session)
    use_case = CreateQuestionUseCase(repository)
    try:
        created_question = await use_case.execute(
            question.question,
            question.for_day,
            question.translations,
        )
    except QuestionDateAlreadyTaken as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    return QuestionResponse.model_validate(created_question)


@router.get(
    "/list", response_model=Annotated[list[QuestionResponse], Field(max_length=100)]
)
async def list_questions(
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> list[QuestionResponse]:
    repository = SqlAlchemyQuestionRepository(session)
    use_case = ListQuestionsUseCase(repository)
    questions = await use_case.execute(limit=limit, offset=offset)
    return [QuestionResponse.model_validate(question) for question in questions]


@router.get(
    "/today",
    response_model=QuestionResponse,
    responses={404: {"description": "No question is scheduled for the local day"}},
)
async def get_today_question(
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    now: Annotated[datetime, Depends(utc_now)],
    cache: Annotated[Cache, Depends(get_cache)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> QuestionResponse:
    repository = SqlAlchemyQuestionRepository(session)
    day = local_day(now, user.timezone)
    revision = await repository.get_day_cache_revision(day)
    await session.rollback()
    midnight = datetime.combine(
        day + timedelta(days=1), time.min, tzinfo=ZoneInfo(user.timezone)
    )
    ttl = min(
        settings.cache_question_max_ttl_seconds,
        int((midnight.astimezone(UTC) - now.astimezone(UTC)).total_seconds()),
    )

    async def load() -> QuestionResponse:
        question = await GetQuestionOfDay(repository).execute(user.timezone, now=now)
        return QuestionResponse.model_validate(question)

    try:
        if revision is None:
            raise NoQuestionScheduled
        return await cache.get_or_load(
            f"{PREFIX}:question:{day.isoformat()}:{revision}",
            load,
            ttl,
            kind="question",
            model=QuestionResponse,
        )
    except NoQuestionScheduled as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
