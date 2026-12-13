"""Process liveness is independent of readiness of external services."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeout
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout

from core.database import engine
from core.settings import Settings, get_settings
from infrastructure.redis.client import RedisClient, get_security_redis

router = APIRouter(tags=["Health"])
DependencyStatus = Literal["ok", "timeout", "unavailable"]


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


class DependencyChecks(BaseModel):
    postgres: DependencyStatus
    redis: DependencyStatus


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: DependencyChecks


async def probe_postgres() -> bool:
    async with engine.connect() as connection:
        result: object = await connection.scalar(text("SELECT 1"))
        return result == 1


async def check_dependency(
    probe: Callable[[], Awaitable[bool]], seconds: float
) -> DependencyStatus:
    try:
        async with asyncio.timeout(seconds):
            return "ok" if await probe() else "unavailable"
    except (TimeoutError, DatabaseTimeout, RedisTimeout):
        return "timeout"
    except (OSError, SQLAlchemyError, RedisError):
        return "unavailable"


@router.get("/healthcheck")
async def healthcheck(response: Response) -> LivenessResponse:
    response.headers["Cache-Control"] = "no-store"
    return LivenessResponse()


@router.get("/readyz", responses={503: {"model": ReadinessResponse}})
async def readiness(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    redis: Annotated[RedisClient, Depends(get_security_redis)],
) -> ReadinessResponse:
    seconds = settings.readiness_timeout_seconds
    redis_probe = (
        redis.writable if settings.redis_security_url is not None else redis.ping
    )
    postgres, redis_status = await asyncio.gather(
        check_dependency(probe_postgres, seconds),
        check_dependency(redis_probe, seconds),
    )
    ready = postgres == redis_status == "ok"
    response.status_code = 200 if ready else 503
    response.headers["Cache-Control"] = "no-store"
    return ReadinessResponse(
        status="ready" if ready else "not_ready",
        checks=DependencyChecks(postgres=postgres, redis=redis_status),
    )
