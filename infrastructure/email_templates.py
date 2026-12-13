import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from core.email import EmailMessageContent
from core.localization import DEFAULT_LOCALE
from core.settings import Settings


@dataclass(frozen=True)
class WelcomeContext:
    name: str | None
    url: str
    locale: str = DEFAULT_LOCALE


@dataclass(frozen=True)
class PasswordResetContext:
    url: str = field(repr=False)
    ttl_minutes: int
    locale: str = DEFAULT_LOCALE


@dataclass(frozen=True)
class ReminderContext:
    question: str
    url: str
    locale: str = DEFAULT_LOCALE


_directory = Path(__file__).resolve().parents[1] / "templates" / "email"
_copy = json.loads((_directory / "copy.json").read_text(encoding="utf-8"))
_templates = Environment(
    loader=FileSystemLoader(_directory),
    autoescape=select_autoescape(),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
_templates.globals.update(
    brand="Olea",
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
    locale = ctx.locale if ctx.locale in _copy["footer"] else DEFAULT_LOCALE
    match ctx:
        case WelcomeContext():
            template = "welcome"
        case PasswordResetContext():
            template = "password_reset"
        case ReminderContext():
            template = "reminder"
    copy = {
        key: value.get(locale, value[DEFAULT_LOCALE])
        for key, value in _copy[template].items()
    }
    if isinstance(ctx, PasswordResetContext):
        copy["body"] = copy["body"].format(minutes=ctx.ttl_minutes)
    values = {
        "ctx": ctx,
        "copy": copy,
        "subject": copy["subject"],
        "locale": locale,
        "footer": _copy["footer"][locale],
    }
    return EmailMessageContent(
        copy["subject"],
        _templates.get_template(f"{template}.txt").render(**values),
        _templates.get_template(f"{template}.html").render(**values),
    )
