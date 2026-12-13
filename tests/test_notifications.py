import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.database import get_session
from core.settings import get_settings
from infrastructure.tasks.reminders import user_page
from main import create_app
from notifications.domain import PushMessage, PushResult, PushTarget
from notifications.models import DeviceTokenModel, NotificationEventModel
from notifications.outbox import MAX_ATTEMPTS, process_batch
from notifications.provider import get_push_provider
from notifications.repository import SqlAlchemyDeviceRepository
from tests.auth.conftest import authenticated_headers
from users.infrastructure.models import UsersModel

NOW = datetime(2026, 12, 5, 14, 22, tzinfo=UTC)
TOKENS = ("a1" * 32, "b2" * 32, "c3" * 32)
SETTINGS_PATH = "/users/me/notification-settings"


@pytest.fixture
def settings():
    return get_settings().model_copy(update={"reminder_default_hour": 20})


@pytest.fixture
async def api(session: AsyncSession, settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)

    async def test_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = test_session
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def create_user(session: AsyncSession, name: str, **options) -> UsersModel:
    user = UsersModel(email=f"{name}@example.com", role="user", **options)
    session.add(user)
    await session.commit()
    return user


async def add_event(session: AsyncSession, user: UsersModel) -> NotificationEventModel:
    row = NotificationEventModel(
        user_id=user.id,
        local_date=NOW.date(),
        available_at=NOW,
        expires_at=NOW + timedelta(seconds=90),
    )
    session.add(row)
    await session.commit()
    return row


@pytest.mark.integration
async def test_device_registration_and_deletion_require_ownership(
    api: AsyncClient,
    session: AsyncSession,
    settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first_user = await create_user(session, "device-owner")
    first_user_id = first_user.id
    first = await authenticated_headers(session, settings, first_user)
    second_user = await create_user(session, "device-other")
    second_user_id = second_user.id
    second = await authenticated_headers(session, settings, second_user)
    body = {"token": TOKENS[0].upper(), "platform": "ios", "environment": "sandbox"}
    caplog.set_level(logging.INFO, logger="main")

    assert (await api.post("/devices", json=body)).status_code == 401
    created = await api.post("/devices", headers=first, json=body)
    registration_id = await session.scalar(select(DeviceTokenModel.registration_id))
    repeated = await api.post(
        "/devices", headers=first, json={**body, "token": TOKENS[0]}
    )
    assert created.status_code == repeated.status_code == 201
    assert (
        await session.scalar(select(DeviceTokenModel.registration_id))
        == registration_id
    )
    assert (
        created.json()
        == repeated.json()
        == {"id": created.json()["id"], "platform": "ios", "environment": "sandbox"}
    )
    assert (
        await api.delete(f"/devices/{TOKENS[0]}", headers=second)
    ).status_code == 204
    assert await session.scalar(select(func.count()).select_from(DeviceTokenModel)) == 1

    conflict = await api.post(
        "/devices", headers=second, json={**body, "environment": "production"}
    )
    assert conflict.status_code == 409
    assert conflict.headers["X-Error-Code"] == "conflict"
    assert await session.scalar(select(DeviceTokenModel.user_id)) == first_user_id
    assert (
        await session.scalar(select(DeviceTokenModel.registration_id))
        == registration_id
    )
    updated = await api.post(
        "/devices", headers=first, json={**body, "environment": "production"}
    )
    assert updated.status_code == 201
    assert updated.json() == {**created.json(), "environment": "production"}
    assert (
        await session.scalar(select(DeviceTokenModel.registration_id))
        != registration_id
    )
    assert (await api.delete(f"/devices/{TOKENS[0]}", headers=first)).status_code == 204
    assert (await api.post("/devices", headers=second, json=body)).status_code == 201
    assert await session.scalar(select(DeviceTokenModel.user_id)) == second_user_id
    assert (
        await api.delete(f"/devices/{TOKENS[0]}", headers=second)
    ).status_code == 204
    assert await session.scalar(select(DeviceTokenModel.id)) is None
    assert (
        await api.post("/devices", headers=first, json={**body, "token": "not-hex"})
    ).status_code == 422
    assert (
        await api.post("/devices", headers=first, json={**body, "platform": "android"})
    ).status_code == 422
    assert TOKENS[0] not in caplog.text and TOKENS[0].upper() not in caplog.text
    assert "/devices/{token}" in caplog.text


@pytest.mark.integration
async def test_preferences_filter_tick_deduplicate_and_cancel_pending_events(
    api: AsyncClient,
    session: AsyncSession,
    settings,
) -> None:
    due = await create_user(session, "due-notification", timezone="Asia/Kathmandu")
    await create_user(
        session,
        "disabled-notification",
        timezone="Asia/Kathmandu",
        reminder_time=time(20, 7),
        notifications_enabled=False,
    )
    await create_user(
        session,
        "later-notification",
        timezone="Asia/Kathmandu",
        reminder_time=time(20, 8),
    )
    auth = await authenticated_headers(session, settings, due)
    default = await api.get(SETTINGS_PATH, headers=auth)
    assert default.json() == {
        "enabled": True,
        "reminder_time": "20:00",
        "uses_default_time": True,
    }
    assert (
        await api.patch(SETTINGS_PATH, headers=auth, json={"reminder_time": "24:00"})
    ).status_code == 422
    assert (
        await api.patch(SETTINGS_PATH, headers=auth, json={"reminder_time": "20:07"})
    ).json() == {
        "enabled": True,
        "reminder_time": "20:07",
        "uses_default_time": False,
    }

    sessions = async_sessionmaker(session.bind)
    for _ in range(2):
        assert await user_page(sessions, settings, NOW, 0) == [(due.id, NOW.date())]
    event = (await session.scalars(select(NotificationEventModel))).one()
    assert event.user_id == due.id and event.status == "pending"
    assert (
        await api.patch(SETTINGS_PATH, headers=auth, json={"enabled": False})
    ).status_code == 200
    await session.refresh(event)
    assert (event.status, event.reason) == ("skipped", "notifications_disabled")
    assert await user_page(sessions, settings, NOW, 0) == []
    provider = AsyncMock()
    assert await process_batch(sessions, provider, clock=lambda: NOW) == 0
    provider.send.assert_not_awaited()
    assert (
        await api.patch(SETTINGS_PATH, headers=auth, json={"reminder_time": None})
    ).json() == {
        "enabled": False,
        "reminder_time": "20:00",
        "uses_default_time": True,
    }


@pytest.mark.parametrize("result", list(PushResult))
async def test_logging_provider_simulates_outcomes_without_token_or_content(
    settings,
    result: PushResult,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = get_push_provider(
        settings.model_copy(update={"push_logging_result": result})
    )
    with caplog.at_level(logging.INFO):
        actual = await provider.send(
            PushTarget(TOKENS[0], "ios", "sandbox"),
            PushMessage(87, "private title", "private body"),
        )
    assert actual is result
    assert f"push simulated event_id=87 result={result}" in caplog.text
    assert TOKENS[0] not in caplog.text and "private" not in caplog.text


@pytest.mark.integration
async def test_push_retries_only_outstanding_devices_and_deletes_invalid_token(
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = await create_user(session, "outbox-devices")
    repository = SqlAlchemyDeviceRepository(session)
    for token in TOKENS:
        await repository.upsert(user.id, PushTarget(token, "ios", "sandbox"))
    event = await add_event(session, user)
    provider = AsyncMock()
    provider.send.side_effect = [
        PushResult.DELIVERED,
        PushResult.INVALID_TOKEN,
        PushResult.TEMPORARY_ERROR,
        PushResult.DELIVERED,
    ]
    sessions = async_sessionmaker(session.bind)
    with caplog.at_level(logging.INFO):
        assert await process_batch(sessions, provider, clock=lambda: NOW) == 1
    await session.refresh(event)
    assert (event.status, event.attempts, event.available_at) == (
        "pending",
        1,
        NOW + timedelta(seconds=5),
    )
    assert (
        await session.scalars(
            select(DeviceTokenModel.token).order_by(DeviceTokenModel.id)
        )
    ).all() == [TOKENS[0], TOKENS[2]]
    assert f"invalid push token removed user_id={user.id}" in caplog.text
    assert TOKENS[1] not in caplog.text

    assert (
        await process_batch(
            sessions, provider, clock=lambda: NOW + timedelta(seconds=4)
        )
        == 0
    )
    assert (
        await process_batch(
            sessions, provider, clock=lambda: NOW + timedelta(seconds=5)
        )
        == 1
    )
    await session.refresh(event)
    assert (event.status, event.attempts, event.reason) == ("sent", 2, None)
    assert [entry.args[0].token for entry in provider.send.await_args_list] == [
        *TOKENS,
        TOKENS[2],
    ]


@pytest.mark.integration
async def test_outbox_skips_locked_rows_and_bounds_retries(
    session: AsyncSession,
) -> None:
    user = await create_user(session, "outbox-retry-cap")
    await SqlAlchemyDeviceRepository(session).upsert(
        user.id, PushTarget(TOKENS[0], "ios", "sandbox")
    )
    event = await add_event(session, user)
    provider = AsyncMock()
    provider.send.return_value = PushResult.TEMPORARY_ERROR
    sessions = async_sessionmaker(session.bind)
    await session.execute(
        select(NotificationEventModel.id)
        .where(NotificationEventModel.id == event.id)
        .with_for_update()
    )
    assert await process_batch(sessions, provider, clock=lambda: NOW) == 0
    await session.rollback()
    for seconds in (0, 5, 15, 35):
        instant = NOW + timedelta(seconds=seconds)

        def clock(at: datetime = instant) -> datetime:
            return at

        assert await process_batch(sessions, provider, clock=clock) == 1
    await session.refresh(event)
    assert (event.status, event.attempts) == ("failed", MAX_ATTEMPTS)
    assert (
        await process_batch(
            sessions, provider, clock=lambda: NOW + timedelta(seconds=60)
        )
        == 0
    )
    assert provider.send.await_count == MAX_ATTEMPTS
