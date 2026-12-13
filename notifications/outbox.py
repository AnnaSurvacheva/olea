import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from time import monotonic

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.dates import utc_now
from notifications.domain import PushMessage, PushProvider, PushResult, PushTarget
from notifications.models import DeviceTokenModel, NotificationEventModel
from observability.metrics import PUSH_DELIVERIES
from users.infrastructure.models import UsersModel

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 4
BATCH_SIZE = 20


async def process_batch(
    sessions: async_sessionmaker[AsyncSession],
    provider: PushProvider,
    *,
    clock: Callable[[], datetime] = utc_now,
) -> int:
    """Process up to one batch, committing each event's progress independently."""
    processed = 0
    stop_at = monotonic() + 8
    while processed < BATCH_SIZE and monotonic() < stop_at:
        async with sessions.begin() as session:
            now = clock()
            event = await session.scalar(
                select(NotificationEventModel)
                .where(
                    NotificationEventModel.status == "pending",
                    NotificationEventModel.available_at <= now,
                )
                .order_by(
                    NotificationEventModel.available_at, NotificationEventModel.id
                )
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if event is None:
                break
            await process_event(session, provider, event, now)
        processed += 1
    return processed


async def process_event(
    session: AsyncSession,
    provider: PushProvider,
    event: NotificationEventModel,
    now: datetime,
) -> None:
    enabled = await session.scalar(
        select(UsersModel.notifications_enabled).where(UsersModel.id == event.user_id)
    )
    if not enabled:
        event.status, event.reason = "skipped", "notifications_disabled"
        return
    if now >= event.expires_at:
        event.status, event.reason = (
            ("failed" if event.attempts else "skipped"),
            "expired",
        )
        return

    # The registration stays owned by this user until delivery and any invalid
    # token removal end. Ordered locking also serializes overlapping deliveries.
    devices = (
        await session.scalars(
            select(DeviceTokenModel)
            .where(DeviceTokenModel.user_id == event.user_id)
            .order_by(DeviceTokenModel.id)
            .with_for_update()
        )
    ).all()
    delivered = set(event.delivered_registrations)
    outstanding = [
        device for device in devices if device.registration_id not in delivered
    ]
    if not outstanding:
        event.status, event.reason = (
            ("sent", None) if delivered else ("skipped", "no_active_devices")
        )
        return

    event.attempts += 1
    message = PushMessage(
        event.id, "Your daily Olea reminder", "Take a moment to write in your journal."
    )
    temporary_failure = False
    for device in outstanding:
        target = PushTarget(device.token, device.platform, device.environment)
        try:
            async with asyncio.timeout(2):
                result = await provider.send(target, message)
        except OSError:
            result = PushResult.TEMPORARY_ERROR
        PUSH_DELIVERIES.labels(result=result.value).inc()
        if result is PushResult.DELIVERED:
            delivered.add(device.registration_id)
        elif result is PushResult.INVALID_TOKEN:
            await session.execute(
                delete(DeviceTokenModel).where(
                    DeviceTokenModel.id == device.id,
                    DeviceTokenModel.registration_id == device.registration_id,
                )
            )
            logger.info("invalid push token removed user_id=%s", event.user_id)
        else:
            temporary_failure = True

    event.delivered_registrations = sorted(delivered)
    if temporary_failure:
        event.reason = "temporary_delivery_error"
        if event.attempts >= MAX_ATTEMPTS:
            event.status = "failed"
        else:
            event.available_at = now + timedelta(seconds=5 * 2 ** (event.attempts - 1))
    elif delivered:
        event.status, event.reason = "sent", None
    else:
        event.status, event.reason = "skipped", "no_valid_devices"
