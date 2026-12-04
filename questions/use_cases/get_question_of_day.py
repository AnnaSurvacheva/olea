from datetime import datetime

from core.dates import local_day, utc_now
from questions.domain.entities.question import Question
from questions.domain.repositories import QuestionRepository


class NoQuestionScheduled(Exception):
    """Raised when no question is scheduled for the requested date."""

    def __init__(self) -> None:
        super().__init__("На сегодня вопрос не запланирован")


class GetQuestionOfDay:
    def __init__(self, repository: QuestionRepository):
        self.repository = repository

    async def execute(self, timezone: str, *, now: datetime | None = None) -> Question:
        day = local_day(now if now is not None else utc_now(), timezone)
        question = await self.repository.get_for_day(day)
        if question is None:
            raise NoQuestionScheduled
        return question
