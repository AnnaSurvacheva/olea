import smtplib
from email.message import EmailMessage
from typing import Literal

from core.settings import Settings
from infrastructure.smtp import smtp_connection

Delivery = Literal["sent", "stub", "delivery_unknown"]


class ReminderNotSent(OSError):
    """SMTP could not have accepted the message, so sending again is safe."""


def send_reminder_email(settings: Settings, email: str) -> Delivery:
    if settings.email_delivery == "stub":
        return "stub"

    submitting = accepted = False
    try:
        message = EmailMessage()
        message["Subject"] = "Daily journal reminder"
        message["To"] = email
        message.set_content("Take a moment to write in your journal.")
        with smtp_connection(settings, timeout=3) as smtp:
            message["From"] = settings.smtp_from_email
            submitting = True
            smtp.send_message(message)
            accepted = True
    except (OSError, RuntimeError, ValueError) as exc:
        if accepted:
            return "sent"
        if not submitting or isinstance(
            exc,
            (
                smtplib.SMTPSenderRefused,
                smtplib.SMTPRecipientsRefused,
                smtplib.SMTPDataError,
            ),
        ):
            raise ReminderNotSent("SMTP did not accept the reminder") from None
        # A disconnect after DATA can hide a successful submission. Keep the
        # deduplication key rather than resending an ambiguous delivery.
        return "delivery_unknown"
    return "sent"
