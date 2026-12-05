import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager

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
