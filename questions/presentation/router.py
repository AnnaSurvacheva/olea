from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.dates import utc_now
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
) -> QuestionResponse:
    use_case = GetQuestionOfDay(SqlAlchemyQuestionRepository(session))

    try:
        question = await use_case.execute(user.timezone, now=now)
        return QuestionResponse.model_validate(question)
    except NoQuestionScheduled as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
