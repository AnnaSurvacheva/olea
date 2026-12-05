import asyncio
from threading import Event, get_ident
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from kombu.exceptions import OperationalError  # type: ignore[import-untyped]

from core.settings import get_settings
from core.task_dispatcher import PING_TASK, TaskDispatchUnavailable
from core.task_routes import get_task_dispatcher
from infrastructure.tasks import tasks
from infrastructure.tasks.celery_app import create_celery_app
from infrastructure.tasks.dispatcher import CeleryTaskDispatcher
from main import create_app


def test_task_routes_select_distinct_routing_keys() -> None:
    app = create_celery_app(get_settings())
    with app:
        default = app.amqp.router.route({}, PING_TASK)["queue"]
        notifications = app.amqp.router.route({}, "system.notifications.send")["queue"]
        assert default.name == default.routing_key == "default"
        assert notifications.name == notifications.routing_key == "notifications"


async def test_ping_only_probes_database_once_for_same_key(monkeypatch) -> None:
    values: dict[str, str] = {}

    async def reserve(key: str, owner: str, *, nx: bool, ex: int) -> bool:
        assert nx and ex == tasks.LEASE_SECONDS
        if key in values:
            return False
        values[key] = owner
        return True

    async def evaluate(
        script: str, count: int, key: str, owner: str, *args: int
    ) -> int:
        assert count == 1
        if values.get(key) != owner:
            return 0
        if script == tasks._COMPLETE:
            assert args == (tasks.COMPLETED_SECONDS,)
            values[key] = "done"
        else:
            assert script == tasks._RELEASE
            del values[key]
        return 1

    redis = MagicMock()
    redis.__aenter__.return_value = redis
    redis.set = AsyncMock(side_effect=reserve)
    redis.get = AsyncMock(side_effect=values.get)
    redis.eval = AsyncMock(side_effect=evaluate)
    probe = AsyncMock()
    monkeypatch.setattr(tasks, "create_redis_client", lambda _: redis)
    monkeypatch.setattr(tasks, "probe_database", probe)

    settings = get_settings()
    assert await tasks.run_ping(settings, "same-key", 0) == "pong"
    assert await tasks.run_ping(settings, "same-key", 0) == "duplicate"
    probe.assert_awaited_once_with()


async def test_dispatch_publishes_off_the_event_loop() -> None:
    event_loop_thread = get_ident()
    app = MagicMock()
    signature = app.signature.return_value

    def publish(*, retry: bool) -> MagicMock:
        assert get_ident() != event_loop_thread
        assert not retry
        return MagicMock(id="queued-id")

    signature.apply_async.side_effect = publish
    dispatcher = CeleryTaskDispatcher(app)

    assert await dispatcher.dispatch(PING_TASK, idempotency_key="key") == "queued-id"
    app.signature.assert_called_once_with(PING_TASK, kwargs={"idempotency_key": "key"})


async def test_dispatch_maps_broker_failure() -> None:
    app = MagicMock()
    app.signature.return_value.apply_async.side_effect = OperationalError("unavailable")

    with pytest.raises(TaskDispatchUnavailable):
        await CeleryTaskDispatcher(app).dispatch(PING_TASK, idempotency_key="key")


async def test_dispatch_times_out_while_publish_is_blocked(monkeypatch) -> None:
    release = Event()
    app = MagicMock()
    app.signature.return_value.apply_async.side_effect = lambda **_: release.wait(1)
    monkeypatch.setattr("infrastructure.tasks.dispatcher.PUBLISH_TIMEOUT", 0.02)

    try:
        with pytest.raises(TaskDispatchUnavailable):
            await asyncio.wait_for(CeleryTaskDispatcher(app).dispatch(PING_TASK), 0.5)
    finally:
        release.set()


async def test_ping_endpoint_returns_accepted_or_broker_unavailable() -> None:
    app = create_app(get_settings().model_copy(update={"environment": "test"}))
    dispatcher = AsyncMock()
    dispatcher.dispatch.side_effect = ["queued-id", TaskDispatchUnavailable]
    app.dependency_overrides[get_task_dispatcher] = lambda: dispatcher
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as api:
        payload = {"idempotency_key": "key", "delay_seconds": 1}
        accepted = await api.post("/system/tasks/ping", json=payload)
        unavailable = await api.post("/system/tasks/ping", json=payload)
        invalid = await api.post("/system/tasks/ping", json={"idempotency_key": ""})

    assert accepted.status_code == 202
    assert accepted.json() == {"task_id": "queued-id"}
    assert unavailable.status_code == 503
    assert unavailable.json() == {"detail": "Task broker unavailable"}
    assert invalid.status_code == 422
    assert dispatcher.dispatch.await_count == 2
    dispatcher.dispatch.assert_awaited_with(PING_TASK, **payload)


async def test_ping_endpoint_is_absent_in_production() -> None:
    app = create_app(get_settings().model_copy(update={"environment": "production"}))
    assert "/system/tasks/ping" not in app.openapi()["paths"]
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as api:
        response = await api.post("/system/tasks/ping", json={"idempotency_key": "key"})
    assert response.status_code == 404
