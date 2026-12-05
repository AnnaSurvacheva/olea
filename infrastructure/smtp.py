import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from core.email import EmailDelivery, EmailMessageContent, TemporaryEmailError
from core.settings import Settings


@contextmanager
def smtp_connection(settings: Settings, timeout: int) -> Iterator[smtplib.SMTP]:
    if not settings.smtp_host or not settings.smtp_from_email:
        raise RuntimeError("SMTP host and sender email must be configured")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=timeout) as smtp:
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            if settings.smtp_password is None:
                raise RuntimeError("SMTP password is required with SMTP username")
            smtp.login(
                settings.smtp_username, settings.smtp_password.get_secret_value()
            )
        yield smtp


class StubEmailSender:
    def send(self, recipient: str, content: EmailMessageContent) -> EmailDelivery:
        return "stub"


class SmtpEmailSender:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, recipient: str, content: EmailMessageContent) -> EmailDelivery:
        submitting = accepted = False
        try:
            message = EmailMessage()
            message["From"] = self.settings.smtp_from_email
            message["To"] = recipient
            message["Subject"] = content.subject
            message["Message-ID"] = make_msgid()
            message["Date"] = formatdate(usegmt=True)
            message.set_content(content.text)
            message.add_alternative(content.html, subtype="html")
            with smtp_connection(self.settings, timeout=3) as smtp:
                submitting = True
                smtp.send_message(message)
                accepted = True
        except (OSError, RuntimeError, ValueError) as exc:
            if accepted:
                return "sent"
            if isinstance(exc, smtplib.SMTPRecipientsRefused):
                code, _ = next(iter(exc.recipients.values()), (550, b""))
            elif isinstance(exc, smtplib.SMTPResponseException):
                code = exc.smtp_code
            elif submitting:
                # An interrupted SMTP exchange can hide an accepted message.
                return "delivery_unknown"
            elif isinstance(
                exc,
                (
                    ssl.SSLCertVerificationError,
                    smtplib.SMTPNotSupportedError,
                    RuntimeError,
                    ValueError,
                ),
            ):
                return "rejected"
            else:
                raise TemporaryEmailError("SMTP connection failed") from None
            if 400 <= code < 500:
                raise TemporaryEmailError(
                    "SMTP temporarily rejected the message"
                ) from None
            return "rejected"
        return "sent"
