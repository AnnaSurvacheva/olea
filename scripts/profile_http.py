"""Closed-loop HTTP workload for the isolated olea_perf Compose database."""

import argparse
import asyncio
import json
import math
import time
from collections import Counter, defaultdict
from pathlib import Path
from uuid import uuid4

import httpx

PASSWORD = "OleaSyntheticBenchmark-123"
MIX = ("login", "list", "list", "create", "list", "list")


def percentile(values: list[float], fraction: float) -> float:
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


async def benchmark(
    url: str, requests: int, concurrency: int, scenario: str
) -> dict[str, object]:
    operations = MIX if scenario == "mixed" else (scenario,)
    latencies: dict[str, list[float]] = defaultdict(list)
    statuses: Counter[str] = Counter()
    pending = iter(range(requests))
    run_id = uuid4().hex
    async with httpx.AsyncClient(
        base_url=url,
        trust_env=False,
        timeout=20,
        limits=httpx.Limits(
            max_connections=concurrency, max_keepalive_connections=concurrency
        ),
    ) as client:
        tokens = []
        if scenario != "login":
            for user in range(2, 18):
                response = await client.post(
                    "/auth/login",
                    json={
                        "email": f"perf-user-{user}@example.com",
                        "password": PASSWORD,
                    },
                )
                response.raise_for_status()
                tokens.append(response.json()["access_token"])

        async def run_requests() -> None:
            for index in pending:
                operation = operations[index % len(operations)]
                started = time.perf_counter()
                if operation == "login":
                    email = (
                        f"perf-user-{18 + index // len(operations) % 2000}@example.com"
                    )
                    response = await client.post(
                        "/auth/login", json={"email": email, "password": PASSWORD}
                    )
                else:
                    headers = {"Authorization": f"Bearer {tokens[index % len(tokens)]}"}
                    if operation == "list":
                        response = await client.get(
                            "/entries?limit=20", headers=headers
                        )
                    else:
                        headers["Idempotency-Key"] = f"{run_id}-{index}"
                        response = await client.post(
                            "/entries",
                            headers=headers,
                            json={"text": "Synthetic journal entry."},
                        )
                statuses[f"{operation}:{response.status_code}"] += 1
                if response.status_code == (201 if operation == "create" else 200):
                    latencies[operation].append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        await asyncio.gather(*(run_requests() for _ in range(concurrency)))
        elapsed = time.perf_counter() - started

    all_latencies = [value for samples in latencies.values() for value in samples]
    return {
        "scenario": scenario,
        "concurrency": concurrency,
        "requests": requests,
        "elapsed_s": elapsed,
        "status_counts": dict(statuses),
        "errors": requests - len(all_latencies),
        "metrics": {
            name: {
                "count": len(samples),
                "rps": len(samples) / elapsed,
                "p50_ms": percentile(samples, 0.50),
                "p95_ms": percentile(samples, 0.95),
            }
            for name, samples in {"all": all_latencies, **latencies}.items()
            if samples
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18110")
    parser.add_argument("--requests", type=int, default=1200)
    parser.add_argument("--concurrency", type=int, default=24)
    parser.add_argument(
        "--scenario", choices=("mixed", "login", "list", "create"), default="mixed"
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--allow-errors", action="store_true")
    args = parser.parse_args()
    if args.requests <= 0 or args.concurrency <= 0:
        parser.error("requests and concurrency must be positive")
    result = asyncio.run(
        benchmark(args.url, args.requests, args.concurrency, args.scenario)
    )
    output = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(f"{output}\n")
    else:
        print(output)
    if result["errors"] and not args.allow_errors:
        raise SystemExit(f"Unexpected HTTP status counts: {result['status_counts']}")


if __name__ == "__main__":
    main()
