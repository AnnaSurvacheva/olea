import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import uuid4

from celery import Celery, shared_task  # type: ignore[import-untyped]
from celery.utils.log import get_task_logger  # type: ignore[import-untyped]
from kombu.exceptions import KombuError  # type: ignore[import-untyped]
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.dates import utc_now
from core.settings import Settings, get_settings
from infrastructure.redis.client import create_redis_client
from infrastructure.tasks.base import ReliableTask, run_async
from infrastructure.tasks.database import task_sessions
from infrastructure.tasks.reminder_email import (
    Delivery,
    ReminderNotSent,
    send_reminder_email,
)
from infrastructure.tasks.schedule import DISPATCH_REMINDERS, SEND_REMINDER
from users.domain.reminder_time import due_reminder_date
from users.domain.timezones import KNOWN_TIMEZONES
from users.infrastructure.models import UsersModel

logger = get_task_logger(__name__)
PAGE_SIZE = 200
DEDUPE_SECONDS = 27 * 3600
_RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""

Publish = Callable[..., Awaitable[None]]
SendResult = Delivery | Literal["duplicate", "redis_unavailable", "skipped"]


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
    sessions: async_sessionmaker[AsyncSession], zones: Sequence[str], after_user_id: int
) -> list[tuple[int, str]]:
    async with sessions() as session:
        rows = await session.execute(
            select(UsersModel.id, UsersModel.timezone)
            .where(UsersModel.id > after_user_id, UsersModel.timezone.in_(zones))
            .order_by(UsersModel.id)
            .limit(PAGE_SIZE)
        )
        return [(user_id, zone) for user_id, zone in rows]


async def dispatch_page(
    settings: Settings,
    scheduled_for: datetime,
    after_user_id: int,
    publish: Publish,
) -> None:
    if not current_tick(scheduled_for, settings):
        return
    try:
        async with create_redis_client(settings) as redis:
            await redis.ping()
    except RedisError:
        logger.warning("reminder tick skipped reason=redis_unavailable")
        return

    interval = timedelta(seconds=settings.reminder_tick_seconds)
    due_dates = {
        zone: day
        for zone in KNOWN_TIMEZONES
        if (
            day := due_reminder_date(
                zone, settings.reminder_default_hour, scheduled_for, interval
            )
        )
        is not None
    }
    users: list[tuple[int, str]] = []
    if due_dates:
        async with task_sessions() as sessions:
            users = await user_page(sessions, list(due_dates), after_user_id)

    queued = 0
    expires = tick_deadline(scheduled_for, settings)
    for user_id, zone in users:
        if utc_now() >= expires:
            break
        try:
            await publish(
                SEND_REMINDER,
                expires,
                user_id=user_id,
                local_date=due_dates[zone].isoformat(),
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
    settings: Settings, user_id: int, day: date, email: str
) -> SendResult:
    key = f"reminder:{user_id}:{day.isoformat()}"
    owner = uuid4().hex
    async with create_redis_client(settings) as redis:
        try:
            if not await redis.set(key, owner, nx=True, ex=DEDUPE_SECONDS):
                return "duplicate"
        except RedisError:
            logger.warning(
                "reminder skipped reason=redis_unavailable user_id=%s", user_id
            )
            return "redis_unavailable"

        try:
            return await asyncio.to_thread(send_reminder_email, settings, email)
        except ReminderNotSent:
            with suppress(RedisError):
                await redis.eval(_RELEASE, 1, key, owner)
            raise


async def deliver_reminder(
    settings: Settings, user_id: int, day: date, scheduled_for: datetime
) -> SendResult:
    if not current_tick(scheduled_for, settings):
        return "skipped"
    async with task_sessions() as sessions, sessions() as session:
        row = (
            await session.execute(
                select(UsersModel.email, UsersModel.timezone).where(
                    UsersModel.id == user_id
                )
            )
        ).one_or_none()
    if row is None or row.timezone not in KNOWN_TIMEZONES:
        return "skipped"
    interval = timedelta(seconds=settings.reminder_tick_seconds)
    if (
        due_reminder_date(
            row.timezone, settings.reminder_default_hour, scheduled_for, interval
        )
        != day
    ):
        return "skipped"
    if not current_tick(scheduled_for, settings):
        return "skipped"
    return await deliver_once(settings, user_id, day, row.email)


@shared_task(name=DISPATCH_REMINDERS, bind=True, base=ReliableTask)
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


@shared_task(name=SEND_REMINDER, base=ReliableTask)
def send_one(user_id: int, local_date: str, scheduled_for: str) -> SendResult:
    result = run_async(
        deliver_reminder(
            get_settings(),
            user_id,
            date.fromisoformat(local_date),
            datetime.fromisoformat(scheduled_for),
        )
    )
    log = logger.warning if result == "delivery_unknown" else logger.info
    log(
        "reminder delivery user_id=%s local_date=%s result=%s",
        user_id,
        local_date,
        result,
    )
    return result
