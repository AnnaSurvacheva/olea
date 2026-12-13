"""Measure Olea's authenticated journal workload in steady load stages."""

import csv
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import islice
from math import ceil, isfinite
from pathlib import Path
from random import choice
from time import time
from uuid import uuid4

from locust import HttpUser, LoadTestShape, between, events, task
from locust.runners import LocalRunner

from loadtests.seed_users import DEFAULT_ACCOUNTS, PAGE_SIZE, local_host, read_accounts

log = logging.getLogger(__name__)


class OleaUser(HttpUser):
    wait_time = between(0.25, 0.75)

    def on_start(self):
        self.credentials = next(self.environment.olea_accounts)
        self.access_token = ""
        self.refresh_token = ""
        self.cursor = None
        self.client.trust_env = False
        self.login(kind="startup")

    def exchange_tokens(self, path, body, kind):
        with self.client.post(
            path,
            json=body,
            context={"kind": kind},
            catch_response=True,
            timeout=10,
            allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                response.failure(f"Unexpected HTTP {response.status_code}")
                return False
            try:
                payload = response.json()
                access = payload["access_token"]
                refresh = payload["refresh_token"]
                if not all(isinstance(s, str) and s for s in (access, refresh)):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                response.failure("Invalid token response")
                return False
            self.access_token, self.refresh_token = access, refresh
            return True

    def request(
        self, method, path, kind, expected, *, retry=True, headers=None, **kwargs
    ):
        if not self.access_token and not self.login(kind="startup"):
            return None
        request_headers = {
            **(headers or {}),
            "Authorization": f"Bearer {self.access_token}",
        }
        with self.client.request(
            method,
            path,
            name=path,
            headers=request_headers,
            context={"kind": kind},
            catch_response=True,
            timeout=10,
            allow_redirects=False,
            **kwargs,
        ) as response:
            if response.status_code == expected:
                try:
                    payload = response.json()
                    if not isinstance(payload, dict):
                        raise ValueError
                    if path == "/entries" and method == "GET":
                        cursor = payload["next_cursor"]
                        if cursor is not None and not isinstance(cursor, str):
                            raise ValueError
                        if not isinstance(payload["items"], list):
                            raise ValueError
                    elif "id" not in payload:
                        raise ValueError
                except (KeyError, ValueError):
                    response.failure("Invalid API response")
                    return None
                return payload
            response.failure(f"Unexpected HTTP {response.status_code}")

        if response.status_code == 401 and retry:
            if self.exchange_tokens(
                "/auth/refresh", {"refresh_token": self.refresh_token}, "refresh"
            ):
                return self.request(
                    method,
                    path,
                    "retry",
                    expected,
                    retry=False,
                    headers=headers,
                    **kwargs,
                )
            self.access_token = ""
        return None

    @task(70)
    def read(self):
        path = choice(("/users/me", "/questions/today", "/entries"))
        if path != "/entries":
            self.request("GET", path, "read", 200)
            return
        params = {"limit": PAGE_SIZE}
        if self.cursor:
            params["cursor"] = self.cursor
        result = self.request("GET", path, "read", 200, params=params)
        if result is not None:
            self.cursor = result["next_cursor"]

    @task(20)
    def write(self):
        if choice((True, False)):
            self.request(
                "POST",
                "/entries",
                "write",
                201,
                json={"text": "Synthetic journal entry from Locust."},
                headers={"Idempotency-Key": uuid4().hex},
            )
        else:
            self.request(
                "POST", "/mood", "write", 201, json={"score": choice(range(1, 6))}
            )

    @task(10)
    def login(self, kind="login"):
        return self.exchange_tokens("/auth/login", self.credentials, kind)


@dataclass
class Samples:
    latencies: list[float] = field(default_factory=list)
    errors: int = 0
    http_5xx: int = 0

    def record(self, latency, error, status):
        self.latencies.append(latency)
        self.errors += int(error)
        self.http_5xx += int(500 <= status < 600)

    def summary(self, duration):
        values = sorted(self.latencies)
        count = len(values)
        return {
            "requests": count,
            "rps": count / duration,
            "p50_ms": values[ceil(count * 0.50) - 1] if values else None,
            "p95_ms": values[ceil(count * 0.95) - 1] if values else None,
            "p99_ms": values[ceil(count * 0.99) - 1] if values else None,
            "errors": self.errors,
            "error_pct": 100 * self.errors / count if count else None,
            "http_5xx": self.http_5xx,
        }


@dataclass
class Stage:
    users: int
    start: float
    end: float
    total: Samples = field(default_factory=Samples)
    routes: dict[tuple[str, str, str], Samples] = field(default_factory=dict)


class StepLoad(LoadTestShape):
    def __init__(self) -> None:
        super().__init__()
        self.stages: list[Stage] = []
        self.ready_at = None
        self.index = 0
        self.complete = False

    def tick(self):
        options = self.runner.environment.parsed_options
        users = options.stages[self.index]
        now = time()
        if self.get_current_user_count() == users:
            if self.ready_at is None:
                self.ready_at = now + options.settle_seconds
            if len(self.stages) == self.index and now >= self.ready_at:
                self.stages.append(Stage(users, now, now + options.hold_seconds))
                log.info("Measuring %d users for %gs", users, options.hold_seconds)
            if len(self.stages) > self.index and now >= self.stages[-1].end:
                self.index += 1
                self.ready_at = None
                if self.index == len(options.stages):
                    self.complete = True
                    return None
                users = options.stages[self.index]
        return users, options.stage_spawn_rate


def user_counts(value):
    counts = tuple(int(item) for item in value.split(","))
    if not counts or counts[0] < 1 or counts != tuple(sorted(set(counts))):
        raise ValueError("stages must contain strictly increasing positive user counts")
    return counts


@events.init_command_line_parser.add_listener
def add_options(parser):
    parser.add_argument("--accounts", default=DEFAULT_ACCOUNTS, type=Path)
    parser.add_argument(
        "--stages", default=(30, 60, 120, 180, 240, 360, 480), type=user_counts
    )
    parser.add_argument("--stage-spawn-rate", default=20, type=float)
    parser.add_argument("--settle-seconds", default=12, type=float)
    parser.add_argument("--hold-seconds", default=60, type=float)
    parser.add_argument("--p95-ms", default=300, type=float)
    parser.add_argument("--max-error-pct", default=1, type=float)
    parser.add_argument("--min-rps", default=0, type=float)
    parser.add_argument("--require-zero-5xx", action="store_true")


@events.init.add_listener
def configure(environment, runner, **_kwargs):
    options = environment.parsed_options
    try:
        if (
            not isinstance(runner, LocalRunner)
            or not options.headless
            or not options.csv_prefix
        ):
            raise ValueError(
                "use loadtests/run.sh to run Locust in one headless process"
            )
        local_host(environment.host or "")
        limits = (
            options.stage_spawn_rate,
            options.settle_seconds,
            options.hold_seconds,
            options.p95_ms,
            options.max_error_pct,
            options.min_rps,
        )
        if not all(isfinite(limit) for limit in limits) or (
            min(options.stage_spawn_rate, options.hold_seconds, options.p95_ms) <= 0
            or options.settle_seconds < 0
            or not 0 < options.max_error_pct <= 100
            or options.min_rps < 0
        ):
            raise ValueError("invalid load stage or SLO options")
        accounts = list(islice(read_accounts(options.accounts), options.stages[-1]))
        if len({account["email"] for account in accounts}) < options.stages[-1]:
            raise ValueError(
                "one distinct seeded account is required per concurrent user"
            )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f"Load test configuration: {exc}") from exc
    environment.olea_accounts = iter(accounts)
    environment.olea_http_5xx = 0

    @environment.events.request.add_listener
    def record(
        request_type, name, response_time, start_time, response, context, exception, **_
    ):
        status = (response.status_code or 0) if response is not None else 0
        environment.olea_http_5xx += int(500 <= status < 600)
        for stage in reversed(environment.shape_class.stages):
            if stage.start <= start_time < stage.end:
                stage.total.record(response_time, exception is not None, status)
                key = (request_type, name, context["kind"])
                if key not in stage.routes:
                    stage.routes[key] = Samples()
                stage.routes[key].record(response_time, exception is not None, status)
                break


def write_csv(path, rows):
    if rows:
        with path.open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


@events.quitting.add_listener
def check_thresholds(environment, **_kwargs):
    options = environment.parsed_options
    shape = environment.shape_class
    if not isinstance(shape, StepLoad) or not options.csv_prefix:
        return

    stages, routes = [], []
    for stage in shape.stages:
        duration = stage.end - stage.start
        stats = stage.total.summary(duration)
        passed = (
            stats["requests"] > 0
            and stats["p95_ms"] < options.p95_ms
            and stats["error_pct"] < options.max_error_pct
            and stats["rps"] >= options.min_rps
            and (not options.require_zero_5xx or stats["http_5xx"] == 0)
        )
        stage_info = {
            "users": stage.users,
            "start_utc": datetime.fromtimestamp(stage.start, UTC).isoformat(),
            "end_utc": datetime.fromtimestamp(stage.end, UTC).isoformat(),
        }
        stages.append({**stage_info, **stats, "passed": passed})
        for (method, route, kind), samples in sorted(stage.routes.items()):
            routes.append(
                {
                    **stage_info,
                    "method": method,
                    "route": route,
                    "kind": kind,
                    **samples.summary(duration),
                }
            )
        log.info("Stage result %s", stages[-1])

    write_csv(Path(f"{options.csv_prefix}_stages.csv"), stages)
    write_csv(Path(f"{options.csv_prefix}_routes.csv"), routes)
    if not shape.complete or environment.runner.exceptions:
        environment.process_exit_code = 2
    elif not all(stage["passed"] for stage in stages) or (
        options.require_zero_5xx and environment.olea_http_5xx
    ):
        environment.process_exit_code = 1
    else:
        environment.process_exit_code = 0
    log.info("HTTP 5xx across the whole run: %d", environment.olea_http_5xx)
