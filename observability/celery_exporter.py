import os
from collections.abc import Iterator
from contextlib import suppress
from itertools import batched
from pathlib import Path
from threading import Event

from kombu.transport.redis import PRIORITY_STEPS, Channel
from prometheus_client import CollectorRegistry, start_http_server
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.multiprocess import MultiProcessCollector
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from infrastructure.tasks.celery_app import TASK_QUEUES

WORKER_METRIC_DIR = "/var/lib/olea-worker-metrics"
BACKUP_STATUS = Path("/var/lib/olea-backup-metrics/offsite-success")
_WORKER_FAMILIES = {
    "olea_celery_tasks",
    "olea_celery_tasks_active",
    "olea_celery_worker_heartbeat_timestamp_seconds",
    "olea_celery_beat_last_completed_timestamp_seconds",
    "olea_email_deliveries",
    "olea_push_deliveries",
    "olea_retained_records_removed",
    "olea_password_reset_oldest_pending_seconds",
}


class BackupCollector:
    def __init__(self, status_path: Path) -> None:
        self.status_path = status_path

    def collect(self) -> Iterator[Metric]:
        metric = GaugeMetricFamily(
            "olea_backup_offsite_last_success_timestamp_seconds",
            "Unix timestamp of the last successful off-site backup transfer",
        )
        try:
            timestamp = int(self.status_path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            timestamp = 0
        metric.add_metric([], timestamp if 0 < timestamp < 10**12 else 0)
        yield metric


class CeleryCollector:
    def __init__(self, broker: Redis, worker_dir: str) -> None:
        self.broker = broker
        self.worker_metrics = MultiProcessCollector(  # type: ignore[no-untyped-call]
            None, path=worker_dir
        )

    def collect(self) -> Iterator[Metric]:
        broker_up = GaugeMetricFamily(
            "olea_celery_broker_up", "Celery Redis broker reachable"
        )
        queue_depth = GaugeMetricFamily(
            "olea_celery_queue_messages",
            "Pending Celery messages in Redis",
            labels=["queue"],
        )
        try:
            with self.broker.pipeline(transaction=False) as pipeline:
                for queue in TASK_QUEUES:
                    for priority in PRIORITY_STEPS:
                        key = f"{queue}{Channel.sep}{priority}" if priority else queue
                        pipeline.llen(key)
                counts = pipeline.execute()
        except RedisError:
            broker_up.add_metric([], 0)
        else:
            broker_up.add_metric([], 1)
            for queue, lengths in zip(
                TASK_QUEUES, batched(counts, len(PRIORITY_STEPS)), strict=True
            ):
                queue_depth.add_metric([queue], sum(lengths))
            yield queue_depth
        yield broker_up
        # A Celery restart can clear shards between the file listing and read.
        # Redis queue metrics remain available while new shards are created.
        with suppress(FileNotFoundError):
            metrics: Iterator[Metric] = self.worker_metrics.collect()  # type: ignore[no-untyped-call]
            yield from (metric for metric in metrics if metric.name in _WORKER_FAMILIES)


def main() -> None:
    broker = Redis.from_url(
        os.environ["CELERY_BROKER_URL"],
        socket_timeout=1.0,
        socket_connect_timeout=1.0,
        retry=Retry(NoBackoff(), 0),
    )
    registry = CollectorRegistry()
    registry.register(CeleryCollector(broker, WORKER_METRIC_DIR))
    registry.register(BackupCollector(BACKUP_STATUS))
    start_http_server(9808, registry=registry)
    Event().wait()


if __name__ == "__main__":
    main()
