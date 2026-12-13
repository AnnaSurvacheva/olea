import smtplib
import ssl
from email.message import EmailMessage
from unittest.mock import MagicMock

import pytest
from jinja2 import UndefinedError
from pydantic import SecretStr

from core.email import TemporaryEmailError
from core.settings import Settings
from infrastructure.email_templates import (
    PasswordResetContext,
    ReminderContext,
    WelcomeContext,
    _templates,
    render_email,
)
from infrastructure.smtp import SmtpEmailSender, StubEmailSender


@pytest.mark.parametrize(
    ("context", "expected"),
    [
        (WelcomeContext("<A&B>", "https://app.example"), "<A&B>"),
        (
            PasswordResetContext("https://app.example/reset?token=once&v=1", 15),
            "15 minutes",
        ),
        (
            ReminderContext("<Today & tomorrow?>", "https://app.example"),
            "<Today & tomorrow?>",
        ),
    ],
)
def test_email_templates_render_and_escape(context, expected: str) -> None:
    mail = render_email(context)
    assert expected in mail.text
    assert context.url in mail.text
    assert "Olea" in mail.html and "Olea" in mail.text
    assert "{{" not in mail.html + mail.text and "{%" not in mail.html + mail.text
    assert "viewport" in mail.html and "max-width:560px" in mail.html
    if "<" in expected:
        assert expected not in mail.html
        assert "&lt;" in mail.html and "&amp;" in mail.html
    if isinstance(context, PasswordResetContext):
        assert "token=once&amp;v=1" in mail.html
        assert "token=once" not in repr(mail) + repr(context)


def test_email_templates_reject_missing_context() -> None:
    with pytest.raises(UndefinedError):
        _templates.get_template("reminder.html").render(subject="Reminder", ctx={})


@pytest.fixture
def smtp_settings(auth_settings: Settings) -> Settings:
    return auth_settings.model_copy(
        update={
            "email_delivery": "smtp",
            "smtp_host": "mail.example.test",
            "smtp_port": 2525,
            "smtp_from_email": "Olea <no-reply@example.test>",
            "smtp_starttls": True,
            "smtp_username": "mailer",
            "smtp_password": SecretStr("test-smtp-password"),
        }
    )


def test_smtp_sends_both_parts_and_standard_headers(smtp_settings, monkeypatch) -> None:
    smtp = MagicMock()
    smtp.__enter__.return_value = smtp
    connect = MagicMock(return_value=smtp)
    monkeypatch.setattr(smtplib, "SMTP", connect)
    content = render_email(
        PasswordResetContext("https://app.example/reset?token=once", 15)
    )
    assert SmtpEmailSender(smtp_settings).send("reader@example.com", content) == "sent"
    connect.assert_called_once_with("mail.example.test", 2525, timeout=3)
    context = smtp.starttls.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    smtp.login.assert_called_once_with("mailer", "test-smtp-password")
    message: EmailMessage = smtp.send_message.call_args.args[0]
    assert message["From"] == "Olea <no-reply@example.test>"
    assert message["To"] == "reader@example.com"
    assert message["Subject"] == content.subject
    assert message["Date"] and message["Message-ID"]
    assert message.get_content_type() == "multipart/alternative"
    plain = message.get_body(preferencelist=("plain",))
    html = message.get_body(preferencelist=("html",))
    assert plain is not None and "token=once" in plain.get_content()
    assert html is not None and "token=once" in html.get_content()
    assert StubEmailSender().send("reader@example.com", content) == "stub"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (smtplib.SMTPDataError(451, b"secret temporary response"), "retry"),
        (
            smtplib.SMTPRecipientsRefused({"reader@example.com": (450, b"try later")}),
            "retry",
        ),
        (smtplib.SMTPDataError(554, b"permanent response"), "rejected"),
        (smtplib.SMTPServerDisconnected("remote response missing"), "delivery_unknown"),
    ],
)
def test_smtp_distinguishes_rejection_from_unknown_delivery(
    smtp_settings, monkeypatch, error: OSError, expected: str
) -> None:
    smtp = MagicMock()
    smtp.__enter__.return_value = smtp
    smtp.send_message.side_effect = error
    monkeypatch.setattr(smtplib, "SMTP", lambda *args, **kwargs: smtp)
    sender = SmtpEmailSender(smtp_settings)
    content = render_email(WelcomeContext(None, "https://app.example"))
    if expected == "retry":
        with pytest.raises(
            TemporaryEmailError, match="SMTP temporarily rejected"
        ) as exc:
            sender.send("reader@example.com", content)
        assert "secret" not in str(exc.value)
    else:
        assert sender.send("reader@example.com", content) == expected


@pytest.mark.parametrize(
    ("context", "subject", "body"),
    [
        (
            WelcomeContext("Анна", "https://app.example", "ru"),
            "Добро пожаловать в Olea",
            "Добро пожаловать, Анна",
        ),
        (
            PasswordResetContext("https://app.example/reset", 15, "ru"),
            "Сброс пароля Olea",
            "15 мин.",
        ),
        (
            ReminderContext("Что сегодня было важным?", "https://app.example", "ru"),
            "Ежедневное напоминание Olea",
            "Что сегодня было важным?",
        ),
    ],
)
def test_russian_email_copy(context, subject: str, body: str) -> None:
    mail = render_email(context)
    assert mail.subject == subject
    assert '<html lang="ru">' in mail.html
    assert body in mail.text and body in mail.html
    assert context.url in mail.text and context.url in mail.html
