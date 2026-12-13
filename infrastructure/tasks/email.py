from datetime import date, datetime, timedelta
from math import ceil
from typing import Literal
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID

from celery import shared_task  # type: ignore[import-untyped]
from celery.utils.log import get_task_logger  # type: ignore[import-untyped]
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.password_reset_token_service import (
    OpaquePasswordResetTokenService,
)
from auth.infrastructure.repositories.password_reset_token_repository import (
    SqlAlchemyPasswordResetTokenRepository,
)
from core.dates import utc_now
from core.email import EMAIL_TASK, TemporaryEmailError
from core.settings import Settings, get_settings
from infrastructure.email_templates import (
    PasswordResetContext,
    WelcomeContext,
    mail_web_url,
    render_email,
)
from infrastructure.tasks.base import ReliableTask, run_async
from infrastructure.tasks.database import task_sessions
from infrastructure.tasks.email_delivery import SendResult, claim_delivery, send_email
from infrastructure.tasks.reminders import deliver_reminder
from infrastructure.tasks.schedule import DISPATCH_PASSWORD_RESETS
from observability.celery_metrics import PASSWORD_RESET_OLDEST_PENDING
from users.infrastructure.models import UsersModel

logger = get_task_logger(__name__)
WELCOME_TTL = 48 * 3600


async def issue_password_reset(
    session: AsyncSession, settings: Settings, user_id: int, request_id: UUID
) -> tuple[str, PasswordResetContext] | None:
    now = utc_now()
    ttl = timedelta(minutes=settings.password_reset_token_ttl_minutes)
    recipients = await session.execute(
        select(
            UsersModel.email, UsersModel.locale, UsersModel.password_reset_requested_at
        )
        .where(
            UsersModel.id == user_id,
            UsersModel.password_reset_request_id == request_id,
            UsersModel.password_reset_requested_at > now - ttl,
        )
        .with_for_update()
    )
    recipient = recipients.one_or_none()
    if recipient is None or recipient.password_reset_requested_at is None:
        return None

    expires_at = recipient.password_reset_requested_at + ttl
    generated = OpaquePasswordResetTokenService().for_request(
        request_id, settings.jwt_secret_key.get_secret_value()
    )
    await SqlAlchemyPasswordResetTokenRepository(session).create(
        user_id, generated.token_hash, expires_at
    )
    await session.commit()
    url = urlsplit(settings.password_reset_url)
    reset_url = urlunsplit(
        url._replace(query=urlencode({"token": generated.plain_token}))
    )
    return recipient.email, PasswordResetContext(
        reset_url, ceil((expires_at - now).total_seconds() / 60), recipient.locale
    )


async def acknowledge_reset_delivery(
    session: AsyncSession, user_id: int, request_id: UUID
) -> None:
    await session.execute(
        update(UsersModel)
        .where(
            UsersModel.id == user_id, UsersModel.password_reset_request_id == request_id
        )
        .values(password_reset_request_id=None, password_reset_requested_at=None)
    )
    await session.commit()


async def deliver_reset(
    settings: Settings, user_id: int, request_id: UUID
) -> SendResult:
    async def send() -> SendResult:
        try:
            async with task_sessions() as sessions, sessions() as session:
                delivery = await issue_password_reset(
                    session, settings, user_id, request_id
                )
        except (OperationalError, DatabaseTimeoutError, OSError):
            raise TemporaryEmailError("Could not issue password reset token") from None
        if delivery is None:
            return "skipped"
        recipient, context = delivery
        result = await send_email(settings, recipient, render_email(context))
        async with task_sessions() as sessions, sessions() as session:
            await acknowledge_reset_delivery(session, user_id, request_id)
        return result

    result = await claim_delivery(
        settings,
        f"olea:email:reset:{request_id}",
        30,
        send,
        release_after_send=True,
    )
    if result == "redis_unavailable":
        raise TemporaryEmailError("Password reset delivery lease unavailable")
    return result


async def pending_password_resets(
    session: AsyncSession, settings: Settings
) -> list[tuple[int, UUID, datetime]]:
    now = utc_now()
    requests = await session.execute(
        select(
            UsersModel.id,
            UsersModel.password_reset_request_id,
            UsersModel.password_reset_requested_at,
        )
        .where(
            UsersModel.password_reset_request_id.is_not(None),
            UsersModel.password_reset_requested_at
            > now - timedelta(minutes=settings.password_reset_token_ttl_minutes),
            UsersModel.password_reset_requested_at <= now - timedelta(seconds=30),
        )
        .order_by(UsersModel.password_reset_requested_at, UsersModel.id)
        .limit(128)
    )
    return [
        (user_id, request_id, requested_at)
        for user_id, request_id, requested_at in requests
        if request_id is not None and requested_at is not None
    ]


async def load_pending_password_resets(
    settings: Settings,
) -> list[tuple[int, UUID, datetime]]:
    async with task_sessions() as sessions, sessions() as session:
        return await pending_password_resets(session, settings)


@shared_task(name=DISPATCH_PASSWORD_RESETS, base=ReliableTask)  # type: ignore[untyped-decorator]
def dispatch_password_resets() -> int:
    pending = run_async(load_pending_password_resets(get_settings()))
    age = (utc_now() - pending[0][2]).total_seconds() if pending else 0.0
    PASSWORD_RESET_OLDEST_PENDING.set(max(0.0, age))
    for user_id, request_id, _ in pending:
        email_send.apply_async(
            kwargs={
                "kind": "password_reset",
                "user_id": user_id,
                "request_id": str(request_id),
            },
            retry=False,
            expires=60,
            ignore_result=True,
        )
    return len(pending)


async def deliver_welcome(settings: Settings, user_id: int) -> SendResult:
    async with task_sessions() as sessions, sessions() as session:
        row = (
            await session.execute(
                select(
                    UsersModel.email, UsersModel.display_name, UsersModel.locale
                ).where(
                    UsersModel.id == user_id,
                    UsersModel.created_at > utc_now() - timedelta(seconds=WELCOME_TTL),
                )
            )
        ).one_or_none()
    if row is None:
        return "skipped"

    async def send() -> SendResult:
        context = WelcomeContext(row.display_name, mail_web_url(settings), row.locale)
        return await send_email(settings, row.email, render_email(context))

    return await claim_delivery(
        settings, f"olea:email:welcome:{user_id}", WELCOME_TTL, send
    )


@shared_task(name=EMAIL_TASK, base=ReliableTask)  # type: ignore[untyped-decorator]
def email_send(
    kind: Literal["welcome", "password_reset", "reminder"],
    user_id: int,
    *,
    request_id: str | None = None,
    local_date: str | None = None,
    scheduled_for: str | None = None,
) -> SendResult:
    settings = get_settings()
    if kind == "welcome":
        result = run_async(deliver_welcome(settings, user_id))
    elif kind == "password_reset" and request_id is not None:
        result = run_async(deliver_reset(settings, user_id, UUID(request_id)))
    elif kind == "reminder" and local_date is not None and scheduled_for is not None:
        result = run_async(
            deliver_reminder(
                settings,
                user_id,
                date.fromisoformat(local_date),
                datetime.fromisoformat(scheduled_for),
            )
        )
    else:
        raise ValueError("Incomplete email task identifiers")
    log = (
        logger.warning
        if result in {"redis_unavailable", "rejected", "delivery_unknown"}
        else logger.info
    )
    log("email delivery kind=%s user_id=%s result=%s", kind, user_id, result)
    return result
