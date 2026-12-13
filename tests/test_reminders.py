from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from core.email import TemporaryEmailError
from core.settings import get_settings
from infrastructure.tasks import email_delivery, reminders, schedule
from users.domain.reminder_time import due_reminder_date


@pytest.mark.parametrize(
    ("zone", "hour", "tick", "expected"),
    [
        ("UTC", 20, "2026-12-05T20:00:00+00:00", date(2026, 12, 5)),
        ("UTC", 20, "2026-12-05T20:01:00+00:00", None),
        ("UTC", 20, "2026-12-05T19:59:59+00:00", None),
        ("Asia/Kathmandu", 20, "2026-12-05T14:15:59+00:00", date(2026, 12, 5)),
        ("Pacific/Auckland", 2, "2026-12-04T13:00:00+00:00", date(2026, 12, 5)),
        ("America/New_York", 2, "2026-03-08T07:00:00+00:00", date(2026, 3, 8)),
        ("America/New_York", 1, "2026-11-01T05:00:00+00:00", date(2026, 11, 1)),
        ("America/New_York", 1, "2026-11-01T06:00:00+00:00", None),
        ("Pacific/Apia", 0, "2011-12-30T10:00:00+00:00", date(2011, 12, 31)),
    ],
)
def test_due_reminder_date(zone, hour, tick, expected) -> None:
    assert (
        due_reminder_date(
            zone, time(hour), datetime.fromisoformat(tick), timedelta(minutes=1)
        )
        == expected
    )


TICK = datetime(2026, 12, 5, 14, 15, tzinfo=UTC)


@pytest.fixture
def reminder_settings(monkeypatch):
    monkeypatch.setattr(reminders, "utc_now", lambda: TICK)
    return get_settings().model_copy(update={"reminder_default_hour": 20})


@pytest.fixture
def redis_claims(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    claims: dict[str, str] = {}

    def reserve(key: str, owner: str, *, nx: bool, ex: int) -> bool:
        assert nx and ex == reminders.DEDUPE_SECONDS
        if key in claims:
            return False
        claims[key] = owner
        return True

    def release(script: str, count: int, key: str, owner: str) -> None:
        assert script == email_delivery._RELEASE and count == 1 and claims[key] == owner
        del claims[key]

    redis = MagicMock()
    redis.__aenter__.return_value = redis
    redis.set = AsyncMock(side_effect=reserve)
    redis.eval = AsyncMock(side_effect=release)
    monkeypatch.setattr(
        email_delivery, "create_redis_client", lambda _, **kwargs: redis
    )
    return redis


@pytest.fixture
def user_page(monkeypatch):
    @asynccontextmanager
    async def task_sessions():
        yield None

    page = AsyncMock(return_value=[(3, TICK.date())])
    monkeypatch.setattr(reminders, "task_sessions", task_sessions)
    monkeypatch.setattr(reminders, "user_page", page)
    return page


async def test_two_fixed_time_ticks_only_send_one_reminder(
    monkeypatch, reminder_settings, redis_claims, user_page
) -> None:
    send = AsyncMock(return_value="sent")
    monkeypatch.setattr(reminders, "send_email", send)
    deliveries = []

    async def publish(name: str, expires: datetime, **kwargs) -> None:
        assert name == schedule.SEND_REMINDER
        assert expires == TICK + timedelta(
            seconds=reminder_settings.reminder_stale_after_seconds
        )
        assert kwargs["scheduled_for"] == TICK.isoformat()
        deliveries.append(
            await reminders.deliver_once(
                reminder_settings,
                kwargs["user_id"],
                date.fromisoformat(kwargs["local_date"]),
                "test@example.test",
                "Question of the day?",
            )
        )

    for _ in range(2):
        await reminders.dispatch_page(reminder_settings, TICK, 0, publish)

    assert deliveries == ["sent", "duplicate"]
    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args[:2] == (reminder_settings, "test@example.test")
    assert user_page.await_count == 2
    user_page.assert_awaited_with(None, reminder_settings, TICK, 0)


async def test_enqueue_failure_leaves_other_users_and_continuation_eligible(
    monkeypatch, reminder_settings, redis_claims, user_page
) -> None:
    monkeypatch.setattr(reminders, "PAGE_SIZE", 2)
    user_page.return_value = [(3, TICK.date()), (7, TICK.date())]
    publish = AsyncMock(side_effect=[OSError("synthetic publish failure"), None, None])

    await reminders.dispatch_page(reminder_settings, TICK, 0, publish)

    first, second, continuation = publish.await_args_list
    assert first.kwargs["user_id"] == 3
    assert second.kwargs["user_id"] == 7
    assert continuation.args[0] == schedule.DISPATCH_REMINDERS
    assert continuation.kwargs == {
        "after_user_id": 7,
        "scheduled_for": TICK.isoformat(),
    }


async def test_stale_tick_skipped_before_database(
    monkeypatch, reminder_settings
) -> None:
    sessions = Mock()
    monkeypatch.setattr(reminders, "task_sessions", sessions)
    publish = AsyncMock()
    stale = TICK - timedelta(seconds=reminder_settings.reminder_stale_after_seconds)

    await reminders.dispatch_page(reminder_settings, stale, 0, publish)

    sessions.assert_not_called()
    publish.assert_not_awaited()


async def test_redis_outage_leaves_outbox_selection_independent_of_email_delivery(
    reminder_settings, redis_claims, user_page
) -> None:
    redis_claims.set.side_effect = RedisConnectionError
    publish = AsyncMock()

    await reminders.dispatch_page(reminder_settings, TICK, 0, publish)
    result = await reminders.deliver_once(
        reminder_settings, 3, TICK.date(), "test@example.test", "Question of the day?"
    )

    assert result == "redis_unavailable"
    user_page.assert_awaited_once()
    publish.assert_awaited_once()


async def test_known_failure_releases_claim_but_ambiguous_delivery_keeps_it(
    monkeypatch, reminder_settings, redis_claims
) -> None:
    send = AsyncMock(side_effect=[TemporaryEmailError, "delivery_unknown"])
    monkeypatch.setattr(reminders, "send_email", send)

    with pytest.raises(TemporaryEmailError):
        await reminders.deliver_once(
            reminder_settings,
            3,
            TICK.date(),
            "test@example.test",
            "Question of the day?",
        )
    assert (
        await reminders.deliver_once(
            reminder_settings,
            3,
            TICK.date(),
            "test@example.test",
            "Question of the day?",
        )
        == "delivery_unknown"
    )
    assert (
        await reminders.deliver_once(
            reminder_settings,
            3,
            TICK.date(),
            "test@example.test",
            "Question of the day?",
        )
        == "duplicate"
    )
    assert send.call_count == 2
    redis_claims.eval.assert_awaited_once()


def test_beat_uses_aligned_utc_slots_and_expiration(
    monkeypatch, reminder_settings
) -> None:
    now = TICK + timedelta(seconds=20)
    monkeypatch.setattr(schedule, "utc_now", lambda: now)
    entries = schedule.periodic_schedule(reminder_settings)
    tick = entries["dispatch-reminders"]
    timer = tick["schedule"]
    kwargs = tick["kwargs"]
    options = tick["options"]
    assert isinstance(timer, schedule.ReminderSchedule)
    assert isinstance(kwargs, dict)
    assert isinstance(options, dict)
    timer.nowfun = lambda: now

    assert len(entries) == 6
    assert entries["cleanup-old-metadata"]["task"] == schedule.CLEANUP_METADATA
    assert (
        entries["dispatch-password-resets"]["task"] == schedule.DISPATCH_PASSWORD_RESETS
    )
    assert entries["process-push-outbox"]["task"] == schedule.PROCESS_PUSH_OUTBOX
    assert kwargs["scheduled_for"]() == TICK.isoformat()
    assert options["expires"] == 60
    assert timer.is_due(TICK - timedelta(seconds=1)) == (True, 40)
    assert timer.is_due(TICK) == (False, 40)
