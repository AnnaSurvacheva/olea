"""Olea metrics use the olea_ prefix, _total for counters and seconds for time.

Labels are bounded enums or route templates. They never contain request data.
Set PROMETHEUS_MULTIPROC_DIR before importing this module in prefork processes.
"""

import os

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
)
from prometheus_client.multiprocess import MultiProcessCollector

REGISTRY = CollectorRegistry()
ProcessCollector(namespace="olea", registry=REGISTRY)

HTTP_REQUESTS = Counter(
    "olea_http_requests_total",
    "HTTP responses",
    ("method", "handler", "status"),
    registry=REGISTRY,
)
HTTP_DURATION = Histogram(
    "olea_http_request_duration_seconds",
    "Time until the HTTP response is sent",
    ("method", "handler", "status"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.25, 0.5, 0.75, 1.0, 2.0, 5.0, 10.0),
    registry=REGISTRY,
)
# livesum combines active worker gauges. The arbiter removes the dead worker's
# gauge shard on exit, while its counters remain part of the total until restart.
HTTP_IN_PROGRESS = Gauge(
    "olea_http_requests_in_progress",
    "HTTP requests currently in flight",
    multiprocess_mode="livesum",
    registry=REGISTRY,
)
REGISTRATIONS = Counter(
    "olea_registrations_total", "Committed registrations", registry=REGISTRY
)
LOGINS = Counter("olea_logins_total", "Login attempts", ("result",), registry=REGISTRY)
ENTRIES_CREATED = Counter(
    "olea_entries_created_total", "Committed journal entries", registry=REGISTRY
)
MOOD_LOGS_CREATED = Counter(
    "olea_mood_logs_created_total", "Committed mood logs", registry=REGISTRY
)
CACHE_LOOKUPS = Counter(
    "olea_cache_lookups_total",
    "Initial cache lookups",
    ("kind", "result"),
    registry=REGISTRY,
)
RATE_LIMITED = Counter(
    "olea_rate_limited_total",
    "Requests rejected by a quota",
    ("scope",),
    registry=REGISTRY,
)
EMAIL_DELIVERIES = Counter(
    "olea_email_deliveries_total",
    "Email delivery attempts",
    ("result",),
    registry=REGISTRY,
)
PUSH_DELIVERIES = Counter(
    "olea_push_deliveries_total",
    "Push delivery attempts",
    ("result",),
    registry=REGISTRY,
)
RETAINED_RECORDS_REMOVED = Counter(
    "olea_retained_records_removed_total",
    "Service records removed by retention policy",
    ("kind",),
    registry=REGISTRY,
)


def scrape_registry() -> CollectorRegistry:
    if not os.getenv("PROMETHEUS_MULTIPROC_DIR"):
        return REGISTRY
    registry = CollectorRegistry()
    MultiProcessCollector(registry)  # type: ignore[no-untyped-call]
    # Report one stable process for the service, the Gunicorn arbiter.
    ProcessCollector(namespace="olea", pid=lambda: os.getppid(), registry=registry)
    return registry
