import asyncio
import json
import os
from datetime import UTC, datetime
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.presentation.rate_limit import get_rate_limiter
from core.email import EMAIL_TASK, PasswordResetRequested, ReminderDue, UserRegistered
from core.task_dispatcher import TaskDispatchUnavailable
from infrastructure.tasks.email_events import email_task_payload
from users.infrastructure.models import UsersModel


def test_serialized_email_events_contain_only_identifiers_and_schedule() -> None:
    request_id = uuid4()
    tick = datetime(2026, 12, 5, 20, tzinfo=UTC)
    for event, expected in (
        (UserRegistered(5), {"kind": "welcome", "user_id": 5}),
        (
            PasswordResetRequested(5, request_id),
            {"kind": "password_reset", "user_id": 5, "request_id": str(request_id)},
        ),
        (
            ReminderDue(5, tick.date(), tick),
            {
                "kind": "reminder",
                "user_id": 5,
                "local_date": tick.date().isoformat(),
                "scheduled_for": tick.isoformat(),
            },
        ),
    ):
        assert json.loads(json.dumps(email_task_payload(event))) == expected


@pytest.mark.integration
async def test_registration_commits_even_when_redis_and_broker_are_unavailable(
    auth_app, session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    auth_app.dependency_overrides[get_rate_limiter] = lambda: None
    dispatcher = auth_app.state.task_dispatcher
    dispatcher.dispatch.side_effect = TaskDispatchUnavailable
    email = "redis-outage@example.com"
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as api:
        response = await api.post(
            "/auth/register", json={"email": email, "password": "PrivatePass123"}
        )
    assert response.status_code == 201
    stored = await session.scalar(select(UsersModel).where(UsersModel.email == email))
    assert stored is not None
    dispatcher.dispatch.assert_awaited_once_with(
        EMAIL_TASK, kind="welcome", user_id=stored.id
    )
    assert "Email event publication failed event=UserRegistered" in caplog.text
    assert "PrivatePass123" not in caplog.text


async def wait_for_email(mailpit: AsyncClient, recipient: str, subject: str) -> dict:
    deadline = monotonic() + 15
    while monotonic() < deadline:
        response = await mailpit.get(
            "/api/v1/search", params={"query": f"to:{recipient}"}
        )
        response.raise_for_status()
        for message in response.json()["messages"]:
            if message["Subject"] == subject:
                details = await mailpit.get(f"/api/v1/message/{message['ID']}")
                details.raise_for_status()
                return details.json()
        await asyncio.sleep(0.2)
    raise AssertionError(f"Mailpit did not receive {subject!r}")


@pytest.mark.integration
async def test_registration_and_one_time_reset_arrive_in_mailpit() -> None:
    api_url = os.getenv("TEST_MAIL_API_URL")
    mailpit_url = os.getenv("TEST_MAILPIT_URL")
    if not api_url or not mailpit_url:
        pytest.skip(
            "Set TEST_MAIL_API_URL and TEST_MAILPIT_URL for the isolated Mailpit stack"
        )

    recipient = f"mailpit-{uuid4().hex}@example.com"
    async with (
        AsyncClient(base_url=api_url, trust_env=False) as api,
        AsyncClient(base_url=mailpit_url, trust_env=False) as mailpit,
    ):
        registration = await api.post(
            "/auth/register",
            json={
                "email": recipient,
                "password": "ValidPass123",
                "display_name": "A < B",
            },
        )
        assert registration.status_code == 201
        welcome = await wait_for_email(mailpit, recipient, "Welcome to Olea")
        assert "A < B" in welcome["Text"]
        assert "A &lt; B" in welcome["HTML"]

        reset = await api.post(
            "/auth/password-reset/request", json={"email": recipient}
        )
        assert reset.status_code == 202
        message = await wait_for_email(mailpit, recipient, "Reset your Olea password")
        (reset_url,) = (word for word in message["Text"].split() if "?token=" in word)
        assert reset_url in message["HTML"]
        token = parse_qs(urlsplit(reset_url).query)["token"][0]
        payload = {"token": token, "new_password": "NewSecurePass123"}
        assert (
            await api.post("/auth/password-reset/confirm", json=payload)
        ).status_code == 200
        assert (
            await api.post("/auth/password-reset/confirm", json=payload)
        ).status_code == 401
