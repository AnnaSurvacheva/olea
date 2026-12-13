from datetime import date

from sqlalchemy import String, literal_column, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from questions.domain.entities.question import Question
from questions.domain.exceptions import QuestionDateAlreadyTaken
from questions.infrastructure.models import QuestionModel


class SqlAlchemyQuestionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _to_entity(model: QuestionModel) -> Question:
        return Question(
            id=model.id,
            question=model.question,
            created_at=model.created_at,
            for_day=model.for_day,
            translations=model.translations,
        )

    async def create(
        self, question: str, for_day: date, translations: dict[str, str] | None = None
    ) -> Question:
        db_question = QuestionModel(
            question=question, for_day=for_day, translations=translations or {}
        )
        self.session.add(db_question)

        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            constraint_name = getattr(
                getattr(exc.orig, "diag", None),
                "constraint_name",
                None,
            ) or getattr(exc.orig, "constraint_name", None)
            if constraint_name == "uq_questions_for_day":
                raise QuestionDateAlreadyTaken(for_day) from exc
            raise
        await self.session.refresh(db_question)

        return self._to_entity(db_question)

    async def get_for_day(self, for_day: date) -> Question | None:
        result = await self.session.scalar(
            select(QuestionModel).where(QuestionModel.for_day == for_day)
        )
        return self._to_entity(result) if result is not None else None

    async def get_day_cache_revision(self, day: date) -> str | None:
        # PostgreSQL changes xmin on updates, including edits through SQLAdmin.
        # Include the row ID to distinguish deletion and recreation in one txn.
        result = (
            await self.session.execute(
                select(QuestionModel.id, literal_column("xmin").cast(String)).where(
                    QuestionModel.for_day == day
                )
            )
        ).one_or_none()
        return None if result is None else f"{result[0]}:{result[1]}"

    async def get_all_questions(
        self, limit: int = 50, offset: int = 0
    ) -> list[Question]:
        if not 1 <= limit <= 100 or not 0 <= offset <= 10_000:
            raise ValueError("Invalid pagination bounds")
        result = await self.session.scalars(
            select(QuestionModel).order_by(QuestionModel.id).limit(limit).offset(offset)
        )
        return [self._to_entity(model) for model in result.all()]

    async def get_all_question(self) -> list[Question]:
        return await self.get_all_questions()
