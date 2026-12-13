"""Register synthetic users and seed two pages of entries on the local stand."""

import argparse
import asyncio
import json
import os
from collections.abc import Iterator
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

DEFAULT_HOST = "http://127.0.0.1:18120"
DEFAULT_ACCOUNTS = Path("loadtests/.env.accounts.jsonl")
PAGE_SIZE = 5


def local_host(host: str) -> str:
    url = urlsplit(host)
    if (
        url.scheme not in {"http", "https"}
        or url.hostname not in {"127.0.0.1", "::1", "localhost"}
        or url.username is not None
        or url.password is not None
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
    ):
        raise ValueError("use a loopback URL for the isolated Olea stand")
    return host.rstrip("/")


def read_accounts(path: Path) -> Iterator[dict[str, str]]:
    with path.open() as file:
        for line in file:
            yield json.loads(line)


async def seed(host: str, output: Path, count: int, concurrency: int) -> None:
    namespace = uuid4().hex[:12]
    indices = iter(range(count))
    completed = 0

    async def create_users(client: httpx.AsyncClient) -> None:
        nonlocal completed
        for index in indices:
            credentials = {
                "email": f"olea-load-{namespace}-{index}@example.com",
                "password": token_urlsafe(27),
            }
            response = await client.post(
                "/auth/register", json={**credentials, "timezone": "UTC"}
            )
            response.raise_for_status()
            response = await client.post("/auth/login", json=credentials)
            response.raise_for_status()
            headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
            for offset in range(PAGE_SIZE + 1):
                response = await client.post(
                    "/entries",
                    json={"text": f"Synthetic load-test entry {offset}."},
                    headers={**headers, "Idempotency-Key": uuid4().hex},
                )
                response.raise_for_status()
            for path in ("/users/me", "/questions/today"):
                response = await client.get(path, headers=headers)
                response.raise_for_status()
            file.write(json.dumps(credentials) + "\n")
            file.flush()
            completed += 1

    # Refuse to overwrite the pool from a previous run.
    with os.fdopen(
        os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as file:
        async with (
            httpx.AsyncClient(base_url=host, timeout=15, trust_env=False) as client,
            asyncio.TaskGroup() as group,
        ):
            for _ in range(min(count, concurrency)):
                group.create_task(create_users(client))
    print(f"Prepared {completed} users in {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST, type=local_host)
    parser.add_argument("--output", default=DEFAULT_ACCOUNTS, type=Path)
    parser.add_argument("--count", default=480, type=int)
    parser.add_argument("--concurrency", default=6, type=int)
    args = parser.parse_args()
    if args.count < 1 or args.concurrency < 1:
        parser.error("count and concurrency must be positive")
    asyncio.run(seed(args.host, args.output, args.count, args.concurrency))


if __name__ == "__main__":
    main()
