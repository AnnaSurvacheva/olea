from typing import Protocol

from celery import signals  # type: ignore[import-untyped]
from celery.worker.state import active_requests  # type: ignore[import-untyped]
from prometheus_client import Counter, Gauge

CELERY_TASKS = Counter(
    "olea_celery_tasks_total", "Completed Celery task attempts", ["task", "result"]
)
CELERY_ACTIVE = Gauge(
    "olea_celery_tasks_active",
    "Currently executing Celery tasks",
    multiprocess_mode="livesum",
)
CELERY_HEARTBEAT = Gauge(
    "olea_celery_worker_heartbeat_timestamp_seconds",
    "Unix timestamp of the last Celery worker heartbeat",
    multiprocess_mode="livemax",
)
BEAT_HEARTBEAT = Gauge(
    "olea_celery_beat_last_completed_timestamp_seconds",
    "Unix timestamp of the last scheduled heartbeat completed by a worker",
    multiprocess_mode="max",
)
PASSWORD_RESET_OLDEST_PENDING = Gauge(
    "olea_password_reset_oldest_pending_seconds",
    "Age of the oldest dispatchable password reset request when last checked",
    multiprocess_mode="mostrecent",
)


class NamedTask(Protocol):
    name: str


def record_success(sender: NamedTask, **kwargs: object) -> None:
    CELERY_TASKS.labels(sender.name, "success").inc()


def record_failure(sender: NamedTask, **kwargs: object) -> None:
    CELERY_TASKS.labels(sender.name, "failed").inc()


def record_retry(sender: NamedTask, **kwargs: object) -> None:
    CELERY_TASKS.labels(sender.name, "retried").inc()


def record_active_tasks(**kwargs: object) -> None:
    # The prefork parent removes finished requests even when a child dies.
    CELERY_ACTIVE.set(len(active_requests))
    CELERY_HEARTBEAT.set_to_current_time()


def connect_worker_metrics() -> None:
    signals.task_success.connect(record_success)
    signals.task_failure.connect(record_failure)
    signals.task_retry.connect(record_retry)
    signals.heartbeat_sent.connect(record_active_tasks)
