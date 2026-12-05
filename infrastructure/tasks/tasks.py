import asyncio
from contextlib import suppress
from typing import Literal, cast
from uuid import uuid4

from celery import shared_task  # type: ignore[import-untyped]
from celery.exceptions import SoftTimeLimitExceeded  # type: ignore[import-untyped]
from celery.utils.log import get_task_logger  # type: ignore[import-untyped]
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core.settings import DatabaseSettings, Settings, get_settings
from core.task_dispatcher import PING_TASK
from infrastructure.redis.client import create_redis_client
from infrastructure.tasks.base import ReliableTask, run_async

logger = get_task_logger(__name__)

# A crashed child stops holding the lease before Redis redelivers the message.
LEASE_SECONDS = 30
COMPLETED_SECONDS = 3600
PingResult = Literal["pong", "duplicate", "busy"]

_COMPLETE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    redis.call('SET', KEYS[1], 'done', 'EX', ARGV[2])
    return 1
end
return 0
"""
_RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


class PingLeaseBusy(Exception):
    """Another attempt still holds the lease for this ping."""


async def probe_database() -> None:
    # The worker child owns the engine and its event loop for this attempt.
    engine = create_async_engine(
        DatabaseSettings().database_url.get_secret_value(),
        hide_parameters=True,
        poolclass=NullPool,
    )
    try:
        session_factory = async_sessionmaker(engine)
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


async def run_ping(
    settings: Settings, idempotency_key: str, delay_seconds: int
) -> PingResult:
    key = f"olea:v1:task:{PING_TASK}:{idempotency_key}"
    owner = uuid4().hex
    async with create_redis_client(settings) as redis:
        if not await redis.set(key, owner, nx=True, ex=LEASE_SECONDS):
            return "duplicate" if await redis.get(key) == "done" else "busy"

        try:
            await asyncio.sleep(delay_seconds)
            await probe_database()
            if await redis.eval(_COMPLETE, 1, key, owner, COMPLETED_SECONDS):
                return "pong"
            return "busy"
        finally:
            # After completion the value is 'done', so this only releases a
            # lease when the attempt failed before recording completion.
            with suppress(RedisError):
                await redis.eval(_RELEASE, 1, key, owner)


@shared_task(name=PING_TASK, bind=True, base=ReliableTask)
def ping(
    self: ReliableTask, idempotency_key: str, delay_seconds: int = 0
) -> dict[str, str]:
    request = self.request
    attempt = cast(int, request.retries) + 1
    logger.info(
        "ping started task_id=%s attempt=%s redelivered=%s",
        request.id,
        attempt,
        request.delivery_info.get("redelivered", False),
    )
    try:
        result = run_async(run_ping(get_settings(), idempotency_key, delay_seconds))
    except SoftTimeLimitExceeded:
        logger.warning(
            "ping soft time limit task_id=%s attempt=%s", request.id, attempt
        )
        raise
    if result == "busy":
        # A replacement child can receive the task immediately after worker
        # loss. Retrying lets it reclaim the lease if its old owner died.
        logger.info("ping lease busy task_id=%s attempt=%s", request.id, attempt)
        raise self.retry(exc=PingLeaseBusy(), countdown=LEASE_SECONDS)
    logger.info(
        "ping finished task_id=%s attempt=%s result=%s", request.id, attempt, result
    )
    return {"status": result}
