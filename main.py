import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from auth.presentation.error_handler import register_auth_error
from auth.presentation.router import router as auth_router
from core.admin import setup_admin
from core.middleware import SecureFastAPI
from core.settings import Settings, get_settings
from entries.presentation.router import router as entries_router
from mood.presentation.router import router as mood_router
from questions.presentation.router import router as question_router
from users.presentation.error_handlers import register_user_error_handlers
from users.presentation.router import router as users_router

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = SecureFastAPI(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    app.include_router(auth_router)
    app.include_router(question_router)
    app.include_router(users_router)
    app.include_router(entries_router)
    app.include_router(mood_router)

    register_auth_error(app)
    register_user_error_handlers(app)

    setup_admin(app=app, settings=settings)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        start = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            logger.error(
                "Ошибка: %s %s",
                request.method,
                request.url.path,
            )
            return JSONResponse({"detail": "Internal server error"}, status_code=500)

        duration_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %s (%.1f мс)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    return app


app = create_app()
