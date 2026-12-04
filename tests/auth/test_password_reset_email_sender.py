import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Self
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.models import PasswordResetTokenModel
from auth.infrastructure.password_reset_email_sender import (
    SmtpPasswordResetEmailSender,
)
from auth.infrastructure.password_reset_token_service import (
    OpaquePasswordResetTokenService,
)
from auth.presentation.router import deliver_reset_email
from core.settings import Settings, get_settings


class FakeSMTP:
    def __init__(self, host: str, port: int, timeout: int) -> None:
        self.connection = (host, port, timeout)
        self.started_tls = False
        self.login_credentials: tuple[str, str] | None = None
        self.message: EmailMessage | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        pass

    def starttls(self, *, context: ssl.SSLContext) -> None:
        assert context.check_hostname
        assert context.verify_mode == ssl.CERT_REQUIRED
        self.started_tls = True

    def login(self, username: str, password: str) -> None:
        self.login_credentials = (username, password)

    def send_message(self, message: EmailMessage) -> None:
        self.message = message


@pytest.mark.integration
@pytest.mark.parametrize("delivery", ["smtp", "stub"])
async def test_reset_request_uses_configured_email_delivery(
    auth_app: FastAPI,
    auth_settings: Settings,
    delivery: str,
    make_user,
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    smtp = FakeSMTP("mail.example.test", 2525, 10)
    connections: list[tuple[str, int, int]] = []

    def connect(host: str, port: int, timeout: int) -> FakeSMTP:
        connections.append((host, port, timeout))
        return smtp

    monkeypatch.setattr(smtplib, "SMTP", connect)
    settings = auth_settings.model_copy(
        update={
            "email_delivery": delivery,
            "smtp_host": "mail.example.test",
            "smtp_port": 2525,
            "smtp_username": "mailer",
            "smtp_password": SecretStr("test-smtp-password"),
            "smtp_from_email": "no-reply@example.test",
            "smtp_starttls": True,
        }
    )
    auth_app.dependency_overrides[get_settings] = lambda: settings
    user = await make_user()
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/auth/password-reset/request", json={"email": user.email}
        )

    assert response.status_code == 202
    assert response.json().keys() == {"detail"}
    assert "Password reset email delivery failed" not in caplog.text
    stored = await session.scalar(
        select(PasswordResetTokenModel).where(
            PasswordResetTokenModel.user_id == user.id
        )
    )
    assert stored is not None
    if delivery == "stub":
        assert connections == []
        assert smtp.message is None
        return

    assert connections == [("mail.example.test", 2525, 10)]
    assert smtp.started_tls is True
    assert smtp.login_credentials == ("mailer", "test-smtp-password")
    assert smtp.message is not None
    assert smtp.message["To"] == user.email
    reset_url = smtp.message.get_content().split()[-1]
    target = urlsplit(reset_url)
    assert target._replace(query="").geturl() == settings.password_reset_url
    token = parse_qs(target.query)["token"][0]
    assert stored.token_hash == OpaquePasswordResetTokenService.hash_token(token)
    assert token not in response.text + caplog.text


async def test_delivery_failure_logs_no_recipient_or_link(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FailingSender:
        async def send_password_reset(self, email: str, reset_url: str) -> None:
            raise RuntimeError(f"Delivery failed for {email}: {reset_url}")

    with caplog.at_level(logging.ERROR):
        await deliver_reset_email(
            FailingSender(),
            "private-recipient@example.com",
            "https://example.com/reset?token=private-reset-value",
        )
    assert "Password reset email delivery failed" in caplog.text
    assert "private-recipient" not in caplog.text
    assert "private-reset-value" not in caplog.text


@pytest.mark.asyncio
async def test_sender_requires_host_and_from_address(
    auth_settings: Settings,
) -> None:
    sender = SmtpPasswordResetEmailSender(auth_settings)

    with pytest.raises(RuntimeError, match="SMTP host and sender email"):
        await sender.send_password_reset("anna@example.test", "https://example.test")


@pytest.mark.asyncio
async def test_sender_requires_password_when_username_is_configured(
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    smtp = FakeSMTP("mail.example.test", 2525, 10)
    monkeypatch.setattr(smtplib, "SMTP", lambda host, port, timeout: smtp)
    settings_data = auth_settings.model_dump()
    settings_data.update(
        smtp_host="mail.example.test",
        smtp_username="mailer",
        smtp_password=None,
        smtp_from_email="no-reply@example.test",
    )
    settings = Settings(**settings_data)

    with pytest.raises(RuntimeError, match="SMTP password is required"):
        await SmtpPasswordResetEmailSender(settings).send_password_reset(
            "anna@example.test",
            "https://example.test/reset-password",
        )


@pytest.mark.asyncio
async def test_sender_skips_optional_starttls_and_authentication(
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    smtp = FakeSMTP("mail.example.test", 2525, 10)
    monkeypatch.setattr(smtplib, "SMTP", lambda host, port, timeout: smtp)
    settings_data = auth_settings.model_dump()
    settings_data.update(
        smtp_host="mail.example.test",
        smtp_from_email="no-reply@example.test",
        smtp_starttls=False,
    )

    await SmtpPasswordResetEmailSender(Settings(**settings_data)).send_password_reset(
        "anna@example.test",
        "https://example.test/reset-password",
    )

    assert smtp.started_tls is False
    assert smtp.login_credentials is None
    assert smtp.message is not None
