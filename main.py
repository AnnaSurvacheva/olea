import asyncio
import logging
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sentry_sdk import capture_exception
from starlette.middleware.base import RequestResponseEndpoint

from auth.domain.exceptions import PasswordServiceBusy
from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.presentation.error_handler import register_auth_error
from auth.presentation.router import router as auth_router
from core.admin import setup_admin
from core.cache import CacheAside
from core.database import engine
from core.health import router as health_router
from core.local_rate_limit import LocalRegistrationLimiter
from core.logging_config import request_id
from core.middleware import SecureFastAPI
from core.settings import Settings, get_settings
from core.task_routes import router as task_router
from entries.presentation.router import router as entries_router
from infrastructure.redis.cache import RedisCacheStore
from infrastructure.redis.client import RedisClient, create_redis_client
from infrastructure.redis.rate_limit import RedisRateLimiter
from infrastructure.tasks.celery_app import create_celery_app
from infrastructure.tasks.dispatcher import CeleryTaskDispatcher
from mood.presentation.router import router as mood_router
from notifications.router import router as notifications_router
from observability.http import router as metrics_router
from observability.sentry import init_sentry
from observability.sentry_smoke import router as sentry_smoke_router
from questions.presentation.router import router as question_router
from users.presentation.error_handlers import register_user_error_handlers
from users.presentation.router import router as users_router

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    sentry_client = init_sentry(app_settings)
    argon2_executor = ThreadPoolExecutor(
        max_workers=app_settings.argon2_max_concurrency, thread_name_prefix="argon2"
    )
    password_hasher = Argon2PasswordHasher(
        time_cost=app_settings.argon2_time_cost,
        memory_cost=app_settings.argon2_memory_cost,
        parallelism=app_settings.argon2_parallelism,
        executor=argon2_executor,
        max_outstanding=app_settings.argon2_max_concurrency * 2,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        raw = create_redis_client(app_settings)
        redis = RedisClient(raw, app_settings.redis_circuit_breaker_seconds)
        security_raw = (
            create_redis_client(app_settings, security=True)
            if app_settings.redis_security_url is not None
            else raw
        )
        security_redis = (
            RedisClient(security_raw, app_settings.redis_circuit_breaker_seconds)
            if security_raw is not raw
            else redis
        )
        app.state.redis = redis
        app.state.security_redis = security_redis
        app.state.cache = CacheAside(
            RedisCacheStore(redis),
            wait_seconds=app_settings.cache_wait_seconds,
            lock_seconds=app_settings.cache_lock_ttl_seconds,
        )
        app.state.rate_limiter = RedisRateLimiter(security_raw)
        try:
            yield
        finally:
            try:
                await redis.aclose()
                if security_redis is not redis:
                    await security_redis.aclose()
                if sentry_client is not None:
                    await asyncio.to_thread(sentry_client.close)
            finally:
                try:
                    await engine.dispose()
                finally:
                    await asyncio.to_thread(
                        argon2_executor.shutdown, cancel_futures=True
                    )

    app = SecureFastAPI(app_settings, lifespan=lifespan, sentry_client=sentry_client)
    app.state.password_hasher = password_hasher
    app.state.registration_fallback = LocalRegistrationLimiter()
    app.state.task_dispatcher = CeleryTaskDispatcher(
        create_celery_app(app_settings, worker=False)
    )

    app.include_router(auth_router)
    app.include_router(question_router)
    app.include_router(users_router)
    app.include_router(entries_router)
    app.include_router(mood_router)
    app.include_router(notifications_router)
    app.include_router(health_router)
    app.include_router(metrics_router)
    if app_settings.environment != "production":
        app.include_router(task_router)
    if app_settings.sentry_smoke_allowed:
        app.include_router(sentry_smoke_router)

    register_auth_error(app)
    register_user_error_handlers(app)

    setup_admin(app=app, settings=app_settings, password_hasher=password_hasher)

    @app.middleware("http")
    async def log_requests(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        start = time.perf_counter()
        path = request.url.path
        if path.startswith("/devices/"):
            path = "/devices/{token}"

        try:
            response = await call_next(request)
        except PasswordServiceBusy:
            return JSONResponse(
                {"detail": "Authentication temporarily unavailable"},
                status_code=503,
                headers={"Retry-After": "5"},
            )
        except Exception as exc:
            if sentry_client is not None:
                capture_exception(exc)
            logger.error(
                "Ошибка: %s %s request_id=%s",
                request.method,
                path,
                request_id.get(),
            )
            return JSONResponse({"detail": "Internal server error"}, status_code=500)

        duration_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %s (%.1f мс) request_id=%s",
            request.method,
            path,
            response.status_code,
            duration_ms,
            request_id.get(),
        )
        return response

    return app


app = create_app()
