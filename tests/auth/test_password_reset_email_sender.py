import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Self

import pytest

from auth.infrastructure.password_reset_email_sender import (
    SmtpPasswordResetEmailSender,
)
from auth.presentation.router import deliver_reset_email
from core.settings import Settings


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


@pytest.mark.asyncio
async def test_sender_delivers_reset_message_using_smtp(
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    smtp = FakeSMTP("mail.example.test", 2525, 10)
    monkeypatch.setattr(
        smtplib,
        "SMTP",
        lambda host, port, timeout: smtp,
    )
    settings_data = auth_settings.model_dump()
    settings_data.update(
        smtp_host="mail.example.test",
        smtp_port=2525,
        smtp_username="mailer",
        smtp_password="test-smtp-password",
        smtp_from_email="no-reply@example.test",
    )
    settings = Settings(**settings_data)
    sender = SmtpPasswordResetEmailSender(settings)

    await sender.send_password_reset(
        "anna@example.test",
        "https://example.test/reset-password?token=opaque",
    )

    assert smtp.connection == ("mail.example.test", 2525, 10)
    assert smtp.started_tls is True
    assert smtp.login_credentials == ("mailer", "test-smtp-password")
    assert smtp.message is not None
    assert smtp.message["To"] == "anna@example.test"
    assert "opaque" in smtp.message.get_content()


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
