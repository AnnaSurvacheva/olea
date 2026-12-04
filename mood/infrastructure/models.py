from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from mood.domain.log import MAX_MOOD, MIN_MOOD


class MoodLogModel(Base):
    __tablename__ = "mood_logs"
    __table_args__ = (
        CheckConstraint(
            f"score BETWEEN {MIN_MOOD} AND {MAX_MOOD}", name="ck_mood_logs_score"
        ),
        Index("ix_mood_logs_user_created_id", "user_id", "created_at", "id"),
        Index("ix_mood_logs_user_day", "user_id", "day", postgresql_include=["score"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    score: Mapped[int]
    day: Mapped[date]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
