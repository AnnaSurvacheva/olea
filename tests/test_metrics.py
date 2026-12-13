import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from celery import signals  # type: ignore[import-untyped]
from httpx import ASGITransport, AsyncClient
from kombu.transport.redis import Channel  # type: ignore[import-untyped]
from prometheus_client.parser import text_string_to_metric_families
from redis.exceptions import ConnectionError as RedisConnectionError

from core.settings import get_settings
from main import create_app
from observability import celery_metrics
from observability.celery_exporter import BackupCollector, CeleryCollector


async def test_http_metrics_use_templates_and_bounded_unknown_values() -> None:
    app = create_app(get_settings())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as api:
        assert (await api.get("/healthcheck")).status_code == 200
        assert (await api.head("/readyz")).status_code == 405
        assert (await api.get("/openapi.json")).status_code == 200
        for raw_id in (873, 958):
            assert (
                await api.get(f"/entries/{raw_id}?q=private@example.com")
            ).status_code == 401
        for suffix in ("secret-a", "secret-b"):
            assert (await api.get(f"/missing/{suffix}")).status_code == 404
        assert (await api.request("CUSTOM", "/missing/secret-c")).status_code == 404
        response = await api.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "/metrics" not in app.openapi()["paths"]
    assert not any(
        value in response.text
        for value in ("private@example.com", "/entries/873", "secret-a")
    )
    samples = [
        sample
        for metric in text_string_to_metric_families(response.text)
        for sample in metric.samples
    ]
    http = [sample for sample in samples if sample.name == "olea_http_requests_total"]
    assert any(sample.labels["handler"] == "/openapi.json" for sample in http)
    assert any(
        sample.labels
        == {"handler": "/entries/{entry_id}", "method": "GET", "status": "401"}
        for sample in http
    )
    assert {
        sample.labels["method"]
        for sample in http
        if sample.labels["handler"] == "unmatched"
    } >= {"GET", "OTHER"}
    assert not {"/metrics", "/healthcheck", "/readyz"}.intersection(
        sample.labels["handler"] for sample in http
    )
    assert any(
        sample.name == "olea_http_request_duration_seconds_count"
        and sample.labels["handler"] == "/entries/{entry_id}"
        for sample in samples
    )


async def test_in_progress_counts_until_the_response_completes() -> None:
    app = create_app(get_settings())
    entered, release = asyncio.Event(), asyncio.Event()

    @app.get("/metrics-worker-gate")
    async def gate() -> None:
        entered.set()
        await release.wait()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as api:
        task = asyncio.create_task(api.get("/metrics-worker-gate"))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            assert (
                "olea_http_requests_in_progress 1.0" in (await api.get("/metrics")).text
            )
        finally:
            release.set()
            await task
        assert "olea_http_requests_in_progress 0.0" in (await api.get("/metrics")).text


def test_celery_exporter_sums_priorities_and_signals_broker_errors(tmp_path) -> None:
    broker = MagicMock()
    pipeline = broker.pipeline.return_value.__enter__.return_value
    pipeline.execute.return_value = [1, 2, 3, 4, 0, 2, 0, 1]
    collector = CeleryCollector(broker, str(tmp_path))
    samples = [sample for metric in collector.collect() for sample in metric.samples]
    pipeline.llen.assert_any_call(f"notifications{Channel.sep}9")
    assert [(s.labels.get("queue"), s.value) for s in samples] == [
        ("default", 10),
        ("notifications", 3),
        (None, 1),
    ]

    pipeline.execute.side_effect = RedisConnectionError
    samples = [sample for metric in collector.collect() for sample in metric.samples]
    assert [(s.name, s.value) for s in samples] == [("olea_celery_broker_up", 0)]


@pytest.mark.parametrize(
    ("marker", "expected"),
    [(None, 0), ("broken", 0), ("-1", 0), ("1797120000\n", 1797120000)],
)
def test_offsite_backup_metric_reports_success_or_unavailable(
    tmp_path: Path, marker: str | None, expected: int
) -> None:
    status_path = tmp_path / "offsite-success"
    if marker is not None:
        status_path.write_text(marker, encoding="ascii")
    [metric] = list(BackupCollector(status_path).collect())
    [sample] = metric.samples
    assert sample.name == "olea_backup_offsite_last_success_timestamp_seconds"
    assert sample.value == expected


def test_celery_metrics_count_attempt_results_and_active_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class MetricsProbeTask:
        name = "system.test_metrics"

    celery_metrics.connect_worker_metrics()
    task = MetricsProbeTask()
    for event, result in (
        (signals.task_success, "success"),
        (signals.task_failure, "failed"),
        (signals.task_retry, "retried"),
    ):
        counter = celery_metrics.CELERY_TASKS.labels(task.name, result)
        before = list(counter.collect())[0].samples[0].value
        event.send(sender=task)
        assert list(counter.collect())[0].samples[0].value == before + 1

    active = [object(), object()]
    monkeypatch.setattr(celery_metrics, "active_requests", active)
    signals.heartbeat_sent.send(sender=None)
    assert list(celery_metrics.CELERY_ACTIVE.collect())[0].samples[0].value == 2
    active.clear()
    signals.heartbeat_sent.send(sender=None)
    assert list(celery_metrics.CELERY_ACTIVE.collect())[0].samples[0].value == 0
