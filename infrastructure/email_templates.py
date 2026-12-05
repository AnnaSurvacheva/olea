from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from core.email import EmailMessageContent
from core.settings import Settings


@dataclass(frozen=True)
class WelcomeContext:
    name: str | None
    url: str


@dataclass(frozen=True)
class PasswordResetContext:
    url: str = field(repr=False)
    ttl_minutes: int


@dataclass(frozen=True)
class ReminderContext:
    question: str
    url: str


_templates = Environment(
    loader=FileSystemLoader(
        Path(__file__).resolve().parents[1] / "templates" / "email"
    ),
    autoescape=select_autoescape(),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
_templates.globals.update(
    brand="Olea",
    footer="Olea · Your private reflection journal",
    palette={
        "accent": "#305748",
        "background": "#f1f5f0",
        "paper": "#ffffff",
        "ink": "#24382e",
        "border": "#dce7dc",
        "muted": "#52675b",
        "button_text": "#ffffff",
    },
)


def mail_web_url(settings: Settings) -> str:
    if settings.mail_web_url:
        return settings.mail_web_url
    reset_url = urlsplit(settings.password_reset_url)
    return urlunsplit((reset_url.scheme, reset_url.netloc, "/", "", ""))


def render_email(
    ctx: WelcomeContext | PasswordResetContext | ReminderContext,
) -> EmailMessageContent:
    match ctx:
        case WelcomeContext():
            template, subject = "welcome", "Welcome to Olea"
        case PasswordResetContext():
            template, subject = "password_reset", "Reset your Olea password"
        case ReminderContext():
            template, subject = "reminder", "Your daily Olea reminder"
    return EmailMessageContent(
        subject,
        _templates.get_template(f"{template}.txt").render(ctx=ctx, subject=subject),
        _templates.get_template(f"{template}.html").render(ctx=ctx, subject=subject),
    )
