from datetime import datetime, time
from uuid import UUID

from sqlalchemy import DateTime, Index, String, Time, func, text, true
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base


class UsersModel(Base):
    __tablename__ = "users"

    __table_args__ = (
        Index("ix_users_email_lower", func.lower(text("email")), unique=True),
        Index(
            "ix_users_pending_password_reset",
            "password_reset_requested_at",
            "id",
            postgresql_where=text("password_reset_request_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        # TODO: при добавлении аутентификации через Apple почта может быть optional.
        nullable=False,
    )
    hashed_password: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    apple_sub: Mapped[str | None] = mapped_column(
        String(255),
        unique=True,
        nullable=True,
    )
    role: Mapped[str] = mapped_column(
        String(20),
        default="user",
        nullable=False,
    )
    display_name: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    timezone: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        server_default="UTC",
    )
    locale: Mapped[str] = mapped_column(String(35), nullable=False, server_default="en")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    profile_cache_version: Mapped[UUID] = mapped_column(
        server_default=func.gen_random_uuid()
    )
    mood_cache_version: Mapped[UUID] = mapped_column(
        server_default=func.gen_random_uuid()
    )
    password_reset_request_id: Mapped[UUID | None]
    password_reset_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    notifications_enabled: Mapped[bool] = mapped_column(server_default=true())
    reminder_time: Mapped[time | None] = mapped_column(Time(timezone=False))
