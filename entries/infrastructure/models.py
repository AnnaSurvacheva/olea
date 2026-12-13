from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from entries.domain.entry import MAX_ENTRY_LENGTH, MAX_IDEMPOTENCY_KEY_LENGTH

SEARCH_CONFIGURATION = "'pg_catalog.simple'::regconfig"


class EntryModel(Base):
    __tablename__ = "entries"
    __table_args__ = (
        CheckConstraint(
            f"char_length(text) BETWEEN 1 AND {MAX_ENTRY_LENGTH}",
            name="ck_entries_text_length",
        ),
        Index("ix_entries_user_created_id", "user_id", "created_at", "id"),
        Index("ix_entries_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(f"to_tsvector({SEARCH_CONFIGURATION}, text)", persisted=True),
        deferred=True,
        deferred_raiseload=True,
    )


class EntryRequestModel(Base):
    __tablename__ = "entry_idempotency_keys"
    __table_args__ = (
        Index("ix_entry_idempotency_entry", "entry_id"),
        Index("ix_entry_idempotency_created", "created_at"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(
        String(MAX_IDEMPOTENCY_KEY_LENGTH), primary_key=True
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("entries.id", name="fk_entry_idempotency_entry", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
