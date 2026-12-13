from __future__ import annotations

import asyncio
import json
import logging
from threading import Event
from typing import TYPE_CHECKING, Any

import pytest
from celery import signals  # type: ignore[import-untyped]
from celery.beat import Service  # type: ignore[import-untyped]
from celery.contrib.testing.worker import start_worker  # type: ignore[import-untyped]
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sentry_sdk import get_global_scope
from sentry_sdk.client import Client
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from core.settings import Settings
from infrastructure.tasks import worker
from infrastructure.tasks.celery_app import create_celery_app
from infrastructure.tasks.dispatcher import CeleryTaskDispatcher
from main import create_app
from observability.sentry import before_send
from observability.sentry_smoke import SMOKE_TASK

if TYPE_CHECKING:
    from sentry_sdk._types import Event as SentryEvent


class RecordingTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.errors: list[dict[str, Any]] = []
        self.transactions: list[dict[str, Any]] = []
        self.worker_transaction_finished = Event()

    def capture_envelope(self, envelope: Envelope) -> None:
        for item in envelope.items:
            payload = item.payload.json
            if not isinstance(payload, dict):
                continue
            if item.type == "event":
                self.errors.append(payload)
            elif item.type == "transaction":
                self.transactions.append(payload)
                if payload.get("tags", {}).get("service") == "worker" and any(
                    e["tags"]["service"] == "worker" for e in self.errors
                ):
                    self.worker_transaction_finished.set()


def settings_for_sentry(**overrides: Any) -> Settings:
    return Settings(
        **{
            "_env_file": None,
            "jwt_secret_key": SecretStr("local-test-key"),
            "dummy_password_hash": "dummy-hash",
            "sentry_dsn": SecretStr("https://test-key@sentry.example/1"),
            "sentry_environment": "staging",
            "sentry_release": "olea-backend@abc123",
            "sentry_smoke_enabled": True,
            **overrides,
        }
    )


def test_before_send_removes_request_and_task_secrets() -> None:
    event: SentryEvent = {
        "request": {
            "method": "POST",
            "headers": {"Authorization": "bearer-secret", "Cookie": "cookie-secret"},
            "data": {"text": "journal-content"},
            "url": "https://example.test/devices/device-secret",
            "query_string": "token=query-secret",
        },
        "extra": {
            "celery-job": {"task_name": "journal.task", "args": ["argument-secret"]},
            "details": [
                {"EMAIL": "private@example.test", "Refresh-Token": "refresh-secret"},
                {"entry_text": "journal-content", "password": "password-secret"},
            ],
        },
        "exception": {
            "values": [
                {
                    "type": "RuntimeError",
                    "value": "free text with password-secret",
                    "stacktrace": {
                        "frames": [
                            {
                                "filename": "journal.py",
                                "lineno": 42,
                                "vars": {"request": "journal-content"},
                            }
                        ]
                    },
                }
            ]
        },
    }

    assert before_send(event, {}) == {
        "request": {"method": "POST"},
        "extra": {"celery-job": {"task_name": "journal.task"}, "details": [{}, {}]},
        "exception": {
            "values": [
                {
                    "type": "RuntimeError",
                    "stacktrace": {
                        "frames": [{"filename": "journal.py", "lineno": 42}]
                    },
                }
            ]
        },
    }


@pytest.fixture
def recording_transport(monkeypatch: pytest.MonkeyPatch) -> RecordingTransport:
    transport = RecordingTransport()
    monkeypatch.setattr("sentry_sdk.client.make_transport", lambda options: transport)
    global_scope = get_global_scope()
    monkeypatch.setattr(global_scope, "client", global_scope.client)
    return transport


async def test_api_and_celery_smoke_share_a_trace(
    monkeypatch: pytest.MonkeyPatch,
    recording_transport: RecordingTransport,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = settings_for_sentry()
    api = create_app(settings)
    celery_app = create_celery_app(settings)
    publisher = create_celery_app(settings, worker=False)
    celery_app.conf.update(
        broker_url="memory://",
        result_backend="cache+memory://",
        worker_hijack_root_logger=False,
    )
    publisher.conf.update(broker_url="memory://")
    api.state.task_dispatcher = CeleryTaskDispatcher(publisher)
    monkeypatch.setattr(worker, "celery_app", celery_app)
    monkeypatch.setattr(worker, "settings", settings)

    with (
        start_worker(celery_app, perform_ping_check=False),
        caplog.at_level(logging.INFO, logger="main"),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=api), base_url="http://test"
        ) as client:
            failure = await client.post(
                "/_internal/sentry-smoke/api?token=query-secret",
                headers={
                    "Authorization": "Bearer header-secret",
                    "Cookie": "secret=yes",
                },
                json={"text": "private journal entry"},
            )
            dispatched = await client.post("/_internal/sentry-smoke/worker")
            assert (await client.get("/missing")).status_code == 404
            assert (await client.get("/users/me")).status_code == 401
            assert (await client.post("/auth/login", json={})).status_code == 422

        assert await asyncio.to_thread(
            recording_transport.worker_transaction_finished.wait, 8
        )

    assert failure.status_code == 500
    assert dispatched.status_code == 202
    api_error, worker_error = recording_transport.errors
    for error, service, response, error_type in (
        (api_error, "api", failure, "SentryApiSmokeError"),
        (worker_error, "worker", dispatched, "SentryWorkerSmokeError"),
    ):
        assert error["environment"] == "staging"
        assert error["release"] == "olea-backend@abc123"
        assert error["tags"]["service"] == service
        correlation_id = response.headers["X-Request-ID"]
        assert error["tags"]["request_id"] == correlation_id
        assert f"request_id={correlation_id}" in caplog.text
        exception = error["exception"]["values"][-1]
        assert exception["type"] == error_type
        assert any(
            frame["filename"].endswith("observability/sentry_smoke.py")
            and frame["lineno"]
            for frame in exception["stacktrace"]["frames"]
        )

    assert worker_error["extra"]["celery-job"] == {"task_name": SMOKE_TASK}
    publish_trace = next(
        transaction["contexts"]["trace"]
        for transaction in recording_transport.transactions
        if transaction["tags"].get("request_id") == dispatched.headers["X-Request-ID"]
        and transaction["tags"]["service"] == "api"
    )
    assert worker_error["contexts"]["trace"]["trace_id"] == publish_trace["trace_id"]
    payload = json.dumps(recording_transport.errors + recording_transport.transactions)
    for value in (
        "private journal entry",
        "header-secret",
        "query-secret",
        "secret=yes",
    ):
        assert value not in payload


def test_beat_initializes_its_own_service(
    monkeypatch: pytest.MonkeyPatch, recording_transport: RecordingTransport
) -> None:
    settings = settings_for_sentry()
    monkeypatch.setattr(worker, "settings", settings)
    signals.beat_init.send(sender=Service(app=worker.celery_app))
    logger = logging.getLogger("celery.beat")
    try:
        raise RuntimeError("private beat error")
    except RuntimeError:
        logger.exception("failed to schedule a task")

    (error,) = recording_transport.errors
    assert error["tags"]["service"] == "beat"
    assert "private beat error" not in json.dumps(error)


async def test_api_starts_without_dsn_and_smoke_is_off_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_initialized(**options: Any) -> Client:
        pytest.fail("The API did not need to initialize Sentry")

    monkeypatch.setattr("observability.sentry.Client", fail_if_initialized)
    settings = settings_for_sentry(sentry_dsn=SecretStr(""), sentry_smoke_enabled=False)
    api = create_app(settings)
    async with (
        api.router.lifespan_context(api),
        AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client,
    ):
        assert (await client.get("/healthcheck")).status_code == 200
        assert (await client.post("/_internal/sentry-smoke/api")).status_code == 404
    assert SMOKE_TASK not in create_celery_app(settings).tasks


def test_production_sentry_environment_blocks_smoke() -> None:
    settings = settings_for_sentry(sentry_environment="production")
    assert not settings.sentry_smoke_allowed
    assert SMOKE_TASK not in create_celery_app(settings).tasks
