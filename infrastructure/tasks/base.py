import asyncio
from collections.abc import Coroutine
from typing import Any

from celery import Task  # type: ignore[import-untyped]
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeoutError


class ReliableTask(Task):  # type: ignore[misc]
    # Transient infrastructure failures get up to three retries. The cap keeps
    # these retries well inside the Redis visibility window.
    autoretry_for = (
        RedisConnectionError,
        RedisTimeoutError,
        OperationalError,
        DatabaseTimeoutError,
        OSError,
    )
    max_retries = 3
    retry_backoff = True
    retry_backoff_max = 8
    retry_jitter = True


def run_async[T](operation: Coroutine[Any, Any, T]) -> T:
    """Run async code from a synchronous prefork task with its own event loop."""
    return asyncio.run(operation)
