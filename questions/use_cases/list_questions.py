import logging

from questions.domain.entities.question import Question
from questions.domain.repositories import QuestionRepository

logger = logging.getLogger(__name__)


class ListQuestionsUseCase:
    def __init__(self, repository: QuestionRepository) -> None:
        self.repository = repository

    async def execute(self, limit: int = 50, offset: int = 0) -> list[Question]:
        if not 1 <= limit <= 100 or not 0 <= offset <= 10_000:
            raise ValueError("Invalid pagination bounds")
        questions = await self.repository.get_all_questions(limit=limit, offset=offset)
        logger.info("Получено вопросов: %s", len(questions))
        return questions
