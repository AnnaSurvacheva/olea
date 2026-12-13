from datetime import datetime, timedelta

from celery import shared_task  # type: ignore[import-untyped]
from celery.utils.log import get_task_logger  # type: ignore[import-untyped]
from sqlalchemy import delete, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.models import PasswordResetTokenModel, TelegramLaunchModel
from auth.infrastructure.repositories.refresh_token_repository import (
    SqlAlchemyRefreshTokenRepository,
)
from auth.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from auth.use_cases.purge_expired_tokens import PurgeExpiredTokens
from core.dates import utc_now
from core.settings import Settings, get_settings
from entries.infrastructure.models import EntryRequestModel
from infrastructure.tasks.base import ReliableTask, run_async
from infrastructure.tasks.database import task_sessions
from infrastructure.tasks.schedule import CLEANUP_METADATA, CLEANUP_TOKENS
from notifications.models import NotificationEventModel
from observability.metrics import RETAINED_RECORDS_REMOVED
from users.infrastructure.models import UsersModel

logger = get_task_logger(__name__)
METADATA_BATCH = 1000


async def cleanup_tokens(retention_days: int) -> int:
    async with task_sessions() as sessions, sessions() as session:
        return await PurgeExpiredTokens(
            SqlAlchemyRefreshTokenRepository(session),
            SqlAlchemyUnitOfWork(session),
            retention_days,
        ).execute()


async def cleanup_metadata(
    session: AsyncSession, settings: Settings, now: datetime
) -> dict[str, int]:
    operational_cutoff = now - timedelta(days=30)
    reset_candidates = (
        select(PasswordResetTokenModel.id)
        .where(PasswordResetTokenModel.expires_at < now - timedelta(days=1))
        .order_by(PasswordResetTokenModel.expires_at)
        .limit(METADATA_BATCH)
        .with_for_update(skip_locked=True)
    )
    telegram_candidates = (
        select(TelegramLaunchModel.digest)
        .where(TelegramLaunchModel.expires_at <= now)
        .order_by(TelegramLaunchModel.expires_at)
        .limit(METADATA_BATCH)
        .with_for_update(skip_locked=True)
    )
    journal_candidates = (
        select(EntryRequestModel.user_id, EntryRequestModel.key)
        .where(EntryRequestModel.created_at < operational_cutoff)
        .order_by(EntryRequestModel.created_at)
        .limit(METADATA_BATCH)
        .with_for_update(skip_locked=True)
    )
    notification_candidates = (
        select(NotificationEventModel.id)
        .where(NotificationEventModel.expires_at < operational_cutoff)
        .order_by(NotificationEventModel.expires_at)
        .limit(METADATA_BATCH)
        .with_for_update(skip_locked=True)
    )
    pending_candidates = (
        select(UsersModel.id)
        .where(
            UsersModel.password_reset_request_id.is_not(None),
            UsersModel.password_reset_requested_at
            < now - timedelta(minutes=settings.password_reset_token_ttl_minutes),
        )
        .order_by(UsersModel.password_reset_requested_at, UsersModel.id)
        .limit(METADATA_BATCH)
        .with_for_update(skip_locked=True)
    )
    # Each batch commits independently to release row locks and preserve progress.
    statements = {
        "reset_token": delete(PasswordResetTokenModel)
        .where(PasswordResetTokenModel.id.in_(reset_candidates))
        .returning(PasswordResetTokenModel.id),
        "telegram_launch": delete(TelegramLaunchModel)
        .where(TelegramLaunchModel.digest.in_(telegram_candidates))
        .returning(TelegramLaunchModel.digest),
        "entry_replay": delete(EntryRequestModel)
        .where(
            tuple_(EntryRequestModel.user_id, EntryRequestModel.key).in_(
                journal_candidates
            )
        )
        .returning(EntryRequestModel.key),
        "notification": delete(NotificationEventModel)
        .where(NotificationEventModel.id.in_(notification_candidates))
        .returning(NotificationEventModel.id),
        "pending_reset": update(UsersModel)
        .where(UsersModel.id.in_(pending_candidates))
        .values(password_reset_request_id=None, password_reset_requested_at=None)
        .returning(UsersModel.id),
    }
    counts: dict[str, int] = {}
    for kind, statement in statements.items():
        async with session.begin():
            removed = await session.scalars(statement)
            counts[kind] = len(removed.all())
        if counts[kind]:
            RETAINED_RECORDS_REMOVED.labels(kind=kind).inc(counts[kind])
    return counts


async def purge_metadata() -> dict[str, int]:
    async with task_sessions() as sessions, sessions() as session:
        return await cleanup_metadata(session, get_settings(), utc_now())


@shared_task(name=CLEANUP_METADATA, base=ReliableTask)  # type: ignore[untyped-decorator]
def cleanup_old_metadata() -> dict[str, int]:
    return run_async(purge_metadata())


@shared_task(name=CLEANUP_TOKENS, base=ReliableTask)  # type: ignore[untyped-decorator]
def cleanup_expired_tokens() -> int:
    deleted = run_async(
        cleanup_tokens(get_settings().revoked_refresh_token_retention_days)
    )
    logger.info("refresh token cleanup deleted=%s", deleted)
    return deleted
