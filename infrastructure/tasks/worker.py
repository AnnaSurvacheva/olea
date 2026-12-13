import re
from typing import Any

from celery import Task, signals  # type: ignore[import-untyped]
from celery.app import trace  # type: ignore[import-untyped]
from celery.worker.consumer import consumer  # type: ignore[import-untyped]
from sentry_sdk import get_global_scope, set_tag

from core.settings import get_settings
from infrastructure.tasks.celery_app import create_celery_app
from observability.celery_metrics import connect_worker_metrics
from observability.sentry import init_sentry

settings = get_settings()
celery_app = create_celery_app(settings)
connect_worker_metrics()


@signals.worker_init.connect  # type: ignore[untyped-decorator]
def init_worker_sentry(sender: Any, **kwargs: object) -> None:
    if sender.app is celery_app:
        client = init_sentry(settings, service="worker")
        if client is not None:
            # The consumer imports this alias before worker_init. Use the SDK's
            # wrapped tracer for pools that build their tracers in the consumer.
            consumer.build_tracer = trace.build_tracer
            get_global_scope().set_client(client)


@signals.beat_init.connect  # type: ignore[untyped-decorator]
def init_beat_sentry(sender: Any, **kwargs: object) -> None:
    if sender.app is celery_app:
        client = init_sentry(settings, service="beat")
        if client is not None:
            get_global_scope().set_client(client)


@signals.task_prerun.connect  # type: ignore[untyped-decorator]
def tag_task_request(sender: Task, **kwargs: object) -> None:
    if sender.app is celery_app and settings.sentry_dsn.get_secret_value():
        headers = sender.request.headers or {}
        correlation_id = headers.get("request_id")
        if isinstance(correlation_id, str) and re.fullmatch(
            r"[a-f0-9]{32}", correlation_id
        ):
            set_tag("request_id", correlation_id)
