from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from entries.domain.entry import MAX_ENTRY_LENGTH, MAX_IDEMPOTENCY_KEY_LENGTH


class EntryModel(Base):
    __tablename__ = "entries"
    __table_args__ = (
        CheckConstraint(
            f"char_length(text) BETWEEN 1 AND {MAX_ENTRY_LENGTH}",
            name="ck_entries_text_length",
        ),
        Index("ix_entries_user_created_id", "user_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EntryRequestModel(Base):
    __tablename__ = "entry_idempotency_keys"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(
        String(MAX_IDEMPOTENCY_KEY_LENGTH), primary_key=True
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict[str, str | int] | None] = mapped_column(JSONB)
