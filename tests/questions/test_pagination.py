from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from questions.infrastructure.models import QuestionModel
from questions.infrastructure.repositories.question_repository import (
    SqlAlchemyQuestionRepository,
)


@pytest.mark.integration
async def test_repository_applies_pagination_in_database(session: AsyncSession) -> None:
    session.add_all(
        [
            QuestionModel(
                question=f"Question {i}", for_day=date(2035, 1, 1) + timedelta(days=i)
            )
            for i in range(120)
        ]
    )
    await session.commit()
    repository = SqlAlchemyQuestionRepository(session)
    assert len(await repository.get_all_questions()) == 50
    assert len(await repository.get_all_questions(limit=100)) == 100
    page = await repository.get_all_questions(limit=10, offset=110)
    assert [item.question for item in page] == [
        f"Question {i}" for i in range(110, 120)
    ]
    assert await repository.get_all_questions(offset=120) == []


@pytest.mark.parametrize("limit,offset", [(101, 0), (0, 0), (1, -1), (1, 10001)])
async def test_repository_rejects_unbounded_pages(limit: int, offset: int) -> None:
    repository = SqlAlchemyQuestionRepository(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="pagination"):
        await repository.get_all_questions(limit, offset)
