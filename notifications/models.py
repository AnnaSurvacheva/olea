from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from notifications.domain import Platform, PushEnvironment


class DeviceTokenModel(Base):
    __tablename__ = "device_tokens"
    __table_args__ = (
        UniqueConstraint("token", name="uq_device_tokens_token"),
        Index("ix_device_tokens_user_id", "user_id"),
        CheckConstraint("platform = 'ios'", name="ck_device_tokens_platform"),
        CheckConstraint(
            "environment IN ('sandbox', 'production')",
            name="ck_device_tokens_environment",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token: Mapped[str] = mapped_column(String(512))
    platform: Mapped[Platform] = mapped_column(String(16))
    environment: Mapped[PushEnvironment] = mapped_column(String(16))
    registration_id: Mapped[UUID] = mapped_column(server_default=func.gen_random_uuid())
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class NotificationEventModel(Base):
    __tablename__ = "notification_events"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "local_date", name="uq_notification_events_user_day"
        ),
        CheckConstraint(
            "status IN ('pending', 'sent', 'skipped', 'failed')",
            name="ck_notification_events_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_notification_events_attempts"),
        Index(
            "ix_notification_events_pending",
            "available_at",
            "id",
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_notification_events_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    local_date: Mapped[date]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    attempts: Mapped[int] = mapped_column(server_default="0")
    reason: Mapped[str | None] = mapped_column(String(48))
    delivered_registrations: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid), server_default=text("'{}'::uuid[]")
    )
