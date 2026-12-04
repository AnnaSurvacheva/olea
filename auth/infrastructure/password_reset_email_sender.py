import asyncio
import smtplib
import ssl
from email.message import EmailMessage

from core.settings import Settings


class StubPasswordResetEmailSender:
    """Development adapter: deliberately discard messages without logging secrets.

    Tests may override this port with an in-memory recording sender.
    """

    async def send_password_reset(self, email: str, reset_url: str) -> None:
        pass


class SmtpPasswordResetEmailSender:
    """Send reset instructions through a configured SMTP server."""

    def __init__(self, settings: Settings) -> None:
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._username = settings.smtp_username
        self._password = settings.smtp_password
        self._sender = settings.smtp_from_email
        self._starttls = settings.smtp_starttls

    async def send_password_reset(self, email: str, reset_url: str) -> None:
        await asyncio.to_thread(self._send, email, reset_url)

    def _send(self, email: str, reset_url: str) -> None:
        if not self._host or not self._sender:
            raise RuntimeError("SMTP host and sender email must be configured")

        message = EmailMessage()
        message["Subject"] = "Password reset"
        message["From"] = self._sender
        message["To"] = email
        message.set_content(
            f"Use this link to reset your password. The link expires soon: {reset_url}"
        )

        with smtplib.SMTP(self._host, self._port, timeout=10) as smtp:
            if self._starttls:
                smtp.starttls(context=ssl.create_default_context())
            if self._username:
                if self._password is None:
                    raise RuntimeError("SMTP password is required with SMTP username")
                smtp.login(self._username, self._password.get_secret_value())
            smtp.send_message(message)
