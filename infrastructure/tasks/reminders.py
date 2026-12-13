import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta

from celery import Celery, shared_task  # type: ignore[import-untyped]
from celery.utils.log import get_task_logger  # type: ignore[import-untyped]
from kombu.exceptions import KombuError
from redis.exceptions import RedisError
from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.dates import utc_now
from core.email import EMAIL_TASK, ReminderDue
from core.localization import DEFAULT_LOCALE
from core.settings import Settings, get_settings
from infrastructure.email_templates import ReminderContext, mail_web_url, render_email
from infrastructure.tasks.base import ReliableTask, run_async
from infrastructure.tasks.database import task_sessions
from infrastructure.tasks.email_delivery import SendResult, claim_delivery, send_email
from infrastructure.tasks.email_events import email_task_payload
from infrastructure.tasks.schedule import DISPATCH_REMINDERS, SEND_REMINDER
from notifications.models import NotificationEventModel
from questions.infrastructure.repositories.question_repository import (
    SqlAlchemyQuestionRepository,
)
from users.domain.reminder_time import due_reminder_date
from users.domain.timezones import KNOWN_TIMEZONES
from users.infrastructure.models import UsersModel

logger = get_task_logger(__name__)
PAGE_SIZE = 200
DEDUPE_SECONDS = 27 * 3600
Publish = Callable[..., Awaitable[None]]


def tick_deadline(scheduled_for: datetime, settings: Settings) -> datetime:
    return scheduled_for + timedelta(seconds=settings.reminder_stale_after_seconds)


def current_tick(scheduled_for: datetime, settings: Settings) -> bool:
    if scheduled_for.utcoffset() != timedelta(0):
        logger.warning("reminder tick skipped reason=invalid_utc_timestamp")
        return False
    now = utc_now()
    if not scheduled_for <= now < tick_deadline(scheduled_for, settings):
        reason = "future" if now < scheduled_for else "stale"
        logger.info(
            "reminder tick skipped reason=%s scheduled_for=%s", reason, scheduled_for
        )
        return False
    return True


async def user_page(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    scheduled_for: datetime,
    after_user_id: int,
) -> list[tuple[int, date]]:
    reminder_time = func.coalesce(
        UsersModel.reminder_time, time(settings.reminder_default_hour)
    )
    interval = timedelta(seconds=settings.reminder_tick_seconds)
    async with sessions.begin() as session:
        schedules = await session.execute(
            select(UsersModel.timezone, reminder_time)
            .where(
                UsersModel.notifications_enabled,
                UsersModel.id > after_user_id,
            )
            .distinct()
        )
        due = {
            (zone, local_time): day
            for zone, local_time in schedules
            if zone in KNOWN_TIMEZONES
            and (day := due_reminder_date(zone, local_time, scheduled_for, interval))
            is not None
        }
        if not due:
            return []
        rows = await session.execute(
            select(UsersModel.id, UsersModel.timezone, reminder_time)
            .where(
                UsersModel.notifications_enabled,
                UsersModel.id > after_user_id,
                tuple_(UsersModel.timezone, reminder_time).in_(list(due)),
            )
            .order_by(UsersModel.id)
            .limit(PAGE_SIZE)
            .with_for_update(read=True, of=UsersModel)
        )
        users = [(user_id, due[zone, local_time]) for user_id, zone, local_time in rows]
        if users:
            await session.execute(
                insert(NotificationEventModel)
                .values(
                    [
                        {
                            "user_id": user_id,
                            "local_date": day,
                            "available_at": scheduled_for,
                            "expires_at": tick_deadline(scheduled_for, settings),
                        }
                        for user_id, day in users
                    ]
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        NotificationEventModel.user_id,
                        NotificationEventModel.local_date,
                    ]
                )
            )
        return users


async def dispatch_page(
    settings: Settings,
    scheduled_for: datetime,
    after_user_id: int,
    publish: Publish,
) -> None:
    if not current_tick(scheduled_for, settings):
        return
    async with task_sessions() as sessions:
        users = await user_page(sessions, settings, scheduled_for, after_user_id)

    queued = 0
    expires = tick_deadline(scheduled_for, settings)
    for user_id, day in users:
        if utc_now() >= expires:
            break
        try:
            await publish(
                SEND_REMINDER,
                expires,
                user_id=user_id,
                local_date=day.isoformat(),
                scheduled_for=scheduled_for.isoformat(),
            )
            queued += 1
        except (KombuError, RedisError, OSError):
            logger.warning("reminder enqueue failed user_id=%s", user_id)

    logger.info(
        "reminder tick scheduled_for=%s after_user_id=%s found=%s queued=%s",
        scheduled_for,
        after_user_id,
        len(users),
        queued,
    )
    if len(users) == PAGE_SIZE and utc_now() < expires:
        await publish(
            DISPATCH_REMINDERS,
            expires,
            scheduled_for=scheduled_for.isoformat(),
            after_user_id=users[-1][0],
        )


async def deliver_once(
    settings: Settings,
    user_id: int,
    day: date,
    email: str,
    question: str,
    locale: str = DEFAULT_LOCALE,
) -> SendResult:
    async def send() -> SendResult:
        context = ReminderContext(question, mail_web_url(settings), locale)
        return await send_email(settings, email, render_email(context))

    return await claim_delivery(
        settings, f"reminder:{user_id}:{day.isoformat()}", DEDUPE_SECONDS, send
    )


async def deliver_reminder(
    settings: Settings, user_id: int, day: date, scheduled_for: datetime
) -> SendResult:
    if not current_tick(scheduled_for, settings):
        return "skipped"
    async with task_sessions() as sessions, sessions() as session:
        row = (
            await session.execute(
                select(
                    UsersModel.email,
                    UsersModel.timezone,
                    UsersModel.reminder_time,
                    UsersModel.locale,
                ).where(
                    UsersModel.id == user_id,
                    UsersModel.notifications_enabled,
                )
            )
        ).one_or_none()
        question = await SqlAlchemyQuestionRepository(session).get_for_day(day)
    if row is None or row.timezone not in KNOWN_TIMEZONES:
        return "skipped"
    interval = timedelta(seconds=settings.reminder_tick_seconds)
    if (
        due_reminder_date(
            row.timezone,
            row.reminder_time or time(settings.reminder_default_hour),
            scheduled_for,
            interval,
        )
        != day
    ):
        return "skipped"
    if question is None or not current_tick(scheduled_for, settings):
        return "skipped"
    return await deliver_once(
        settings, user_id, day, row.email, question.text_for(row.locale), row.locale
    )


@shared_task(name=DISPATCH_REMINDERS, bind=True, base=ReliableTask)  # type: ignore[untyped-decorator]
def dispatch_due(
    self: ReliableTask, scheduled_for: str, after_user_id: int = 0
) -> None:
    app: Celery = self.app

    async def publish(name: str, expires: datetime, **kwargs: str | int) -> None:
        signature = app.signature(name, kwargs=kwargs)
        await asyncio.to_thread(
            signature.apply_async, expires=expires, retry=False, ignore_result=True
        )

    run_async(
        dispatch_page(
            get_settings(),
            datetime.fromisoformat(scheduled_for),
            after_user_id,
            publish,
        )
    )


@shared_task(name=SEND_REMINDER, bind=True, base=ReliableTask)  # type: ignore[untyped-decorator]
def send_one(
    self: ReliableTask, user_id: int, local_date: str, scheduled_for: str
) -> None:
    settings = get_settings()
    timestamp = datetime.fromisoformat(scheduled_for)
    if not current_tick(timestamp, settings):
        return
    event = ReminderDue(user_id, date.fromisoformat(local_date), timestamp)
    try:
        self.app.signature(EMAIL_TASK, kwargs=email_task_payload(event)).apply_async(
            expires=tick_deadline(timestamp, settings), retry=False, ignore_result=True
        )
    except (KombuError, RedisError, OSError):
        raise OSError("Could not publish reminder email") from None
