import asyncio
from email.message import EmailMessage

from core.settings import Settings
from infrastructure.smtp import smtp_connection


class StubPasswordResetEmailSender:
    """Development adapter: deliberately discard messages without logging secrets.

    Tests may override this port with an in-memory recording sender.
    """

    async def send_password_reset(self, email: str, reset_url: str) -> None:
        pass


class SmtpPasswordResetEmailSender:
    """Send reset instructions through a configured SMTP server."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send_password_reset(self, email: str, reset_url: str) -> None:
        await asyncio.to_thread(self._send, email, reset_url)

    def _send(self, email: str, reset_url: str) -> None:
        message = EmailMessage()
        message["Subject"] = "Password reset"
        message["To"] = email
        message.set_content(
            f"Use this link to reset your password. The link expires soon: {reset_url}"
        )

        with smtp_connection(self._settings, timeout=10) as smtp:
            message["From"] = self._settings.smtp_from_email
            smtp.send_message(message)
