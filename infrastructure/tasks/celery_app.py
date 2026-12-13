from ssl import CERT_REQUIRED

from celery import Celery  # type: ignore[import-untyped]
from kombu.entity import Queue

from core.email import EMAIL_TASK
from core.settings import Settings
from core.task_dispatcher import PING_TASK
from infrastructure.tasks.schedule import (
    DISPATCH_PASSWORD_RESETS,
    PROCESS_PUSH_OUTBOX,
    SEND_REMINDER,
    periodic_schedule,
)
from observability.sentry_smoke import register_smoke_task

SOFT_TIME_LIMIT = 12
HARD_TIME_LIMIT = 20
VISIBILITY_TIMEOUT = 60
PUBLISH_TIMEOUT = 2.0
TASK_QUEUES = ("default", "notifications")


def create_celery_app(settings: Settings, *, worker: bool = True) -> Celery:
    broker = settings.celery_broker_url.get_secret_value()
    backend = settings.celery_result_backend.get_secret_value() if worker else None
    tls = {"ssl_cert_reqs": CERT_REQUIRED, "ssl_check_hostname": True}
    # Only the worker needs a result backend. The API publishes without opening
    # a result subscription. It leaves the message eligible for result storage.
    app = Celery("olea", broker=broker, backend=backend, set_as_current=False)
    app.conf.update(
        accept_content=["json"],
        result_accept_content=["json"],
        task_serializer="json",
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        imports=(
            "infrastructure.tasks.reminders",
            "infrastructure.tasks.cleanup",
            "infrastructure.tasks.email",
            "infrastructure.tasks.push",
        ),
        beat_schedule=periodic_schedule(settings),
        task_queues=tuple(
            Queue(name, routing_key=name)  # type: ignore[no-untyped-call]
            for name in TASK_QUEUES
        ),
        task_default_queue="default",
        task_create_missing_queues=False,
        task_routes={
            PING_TASK: {"queue": "default"},
            SEND_REMINDER: {"queue": "notifications"},
            EMAIL_TASK: {"queue": "notifications"},
            DISPATCH_PASSWORD_RESETS: {"queue": "notifications"},
            PROCESS_PUSH_OUTBOX: {"queue": "notifications"},
            "system.notifications.*": {"queue": "notifications"},
        },
        broker_connection_retry_on_startup=True,
        broker_connection_max_retries=None,
        broker_pool_limit=10 if worker else 0,
        broker_use_ssl=tls if broker.startswith("rediss://") else False,
        broker_transport_options={
            "visibility_timeout": VISIBILITY_TIMEOUT,
            "socket_connect_timeout": 1.0 if worker else 0.5,
            "socket_timeout": 5.0 if worker else 0.5,
            "retry_on_timeout": False,
            **({} if worker else {"max_retries": 0}),
        },
        result_backend_transport_options={"visibility_timeout": VISIBILITY_TIMEOUT},
        redis_backend_use_ssl=tls
        if backend and backend.startswith("rediss://")
        else None,
        visibility_timeout=VISIBILITY_TIMEOUT,
        result_expires=3600,
        redis_socket_connect_timeout=1.0,
        redis_socket_timeout=1.0,
        task_track_started=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        # The prefork pool gets eight seconds to clean up after the soft limit.
        # Visibility also covers the longest retry delay plus a full execution.
        task_soft_time_limit=SOFT_TIME_LIMIT,
        task_time_limit=HARD_TIME_LIMIT,
        worker_prefetch_multiplier=1,
    )
    app.autodiscover_tasks(["infrastructure.tasks"])
    if worker and settings.sentry_smoke_allowed:
        register_smoke_task(app)
    return app
