"""Sentry clients and the data policy for error events and transactions."""

from __future__ import annotations

import logging
from functools import partial
from typing import TYPE_CHECKING, Literal

from celery.exceptions import Retry  # type: ignore[import-untyped]
from fastapi.exceptions import RequestValidationError
from sentry_sdk import Client
from sentry_sdk.integrations import Integration
from sentry_sdk.integrations.atexit import AtexitIntegration
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from starlette.exceptions import HTTPException

from core.settings import Settings

if TYPE_CHECKING:
    from sentry_sdk._types import Event, Hint

_TRACE_RATES = {"local": 1.0, "staging": 1.0, "production": 0.05}
_PRIVATE_FIELDS = {
    "_meta",
    "abs_path",
    "access_token",
    "api_key",
    "args",
    "authorization",
    "body",
    "content",
    "cookie",
    "cookies",
    "db_statement",
    "email",
    "entry_text",
    "headers",
    "http_url",
    "ip_address",
    "kwargs",
    "new_password",
    "old_password",
    "password",
    "password_hash",
    "proxy_authorization",
    "query_string",
    "refresh_token",
    "reset_token",
    "set_cookie",
    "text",
    "token",
    "url_full",
    "url_query",
    "user",
    "vars",
    "x_api_key",
}


def _remove_private_fields(value: object) -> None:
    if isinstance(value, list):
        for item in value:
            _remove_private_fields(item)
    elif isinstance(value, dict):
        for key in list(value):
            if key.lower().replace("-", "_").replace(".", "_") in _PRIVATE_FIELDS:
                del value[key]
            else:
                _remove_private_fields(value[key])


def _scrub(event: Event) -> None:
    request = event.pop("request", {})
    if "method" in request:
        event["request"] = {"method": request["method"]}
    event.pop("breadcrumbs", None)
    event.pop("server_name", None)
    _remove_private_fields(event)


def before_send(event: Event, hint: Hint) -> Event | None:
    exc_info = hint.get("exc_info")
    if exc_info:
        error = exc_info[1]
        if isinstance(error, (RequestValidationError, Retry)) or (
            isinstance(error, HTTPException) and error.status_code < 500
        ):
            return None

    _scrub(event)
    event.pop("logentry", None)
    event.pop("message", None)
    for error_value in event.get("exception", {}).get("values", []):
        # Driver and validation errors can interpolate private values into messages.
        error_value.pop("value", None)
    return event


def before_send_transaction(event: Event, hint: Hint) -> Event:
    _scrub(event)
    spans = event.get("spans")
    if isinstance(spans, list):
        for span in spans:
            if str(span.get("op", "")).startswith("db"):
                span.pop("description", None)
    return event


def _tag_service(event: Event, service: str) -> None:
    event.setdefault("tags", {})["service"] = service


def _send_error(event: Event, hint: Hint, *, service: str) -> Event | None:
    if service == "beat" and "exception" not in event:
        return None
    _tag_service(event, service)
    return before_send(event, hint)


def _send_transaction(event: Event, hint: Hint, *, service: str) -> Event:
    _tag_service(event, service)
    return before_send_transaction(event, hint)


def init_sentry(
    settings: Settings, *, service: Literal["api", "worker", "beat"] = "api"
) -> Client | None:
    dsn = settings.sentry_dsn.get_secret_value().strip()
    if not dsn:
        return None

    integrations: list[Integration] = [
        CeleryIntegration(propagate_traces=True),
        SqlalchemyIntegration(),
    ]
    if service == "api":
        integrations.extend([FastApiIntegration(), StarletteIntegration()])
    else:
        integrations.append(AtexitIntegration())
        if service == "beat":
            integrations.append(
                LoggingIntegration(level=None, event_level=logging.ERROR)
            )

    environment = settings.sentry_deployment
    sample_rate = settings.sentry_traces_sample_rate
    if sample_rate is None:
        sample_rate = _TRACE_RATES[environment]
    return Client(
        dsn=dsn,
        environment=environment,
        release=settings.sentry_release or None,
        traces_sample_rate=sample_rate,
        integrations=integrations,
        default_integrations=False,
        auto_enabling_integrations=False,
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "http_headers": {"request": {"mode": "off"}},
            "cookies": {"mode": "off"},
            "url_query_params": {"mode": "off"},
            "queues": False,
            "database_query_data": False,
            "stack_frame_variables": False,
            "frame_context_lines": 0,
        },
        max_breadcrumbs=0,
        enable_logs=False,
        before_send=partial(_send_error, service=service),
        before_send_transaction=partial(_send_transaction, service=service),
    )
