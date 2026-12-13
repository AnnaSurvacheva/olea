import hmac
import logging
from secrets import token_urlsafe
from typing import Any, ClassVar, cast

from fastapi import FastAPI, HTTPException
from pydantic import TypeAdapter
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from auth.domain.email import normalize_email
from auth.domain.ports import PasswordHasher
from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.presentation.rate_limit import client_ip, enforce_quota
from core.cache import PREFIX, CacheUnavailable
from core.database import AsyncSessionLocal, engine
from core.rate_limit import RateLimiter
from core.settings import Settings, get_settings
from infrastructure.redis.client import RedisClient
from questions.infrastructure.models import QuestionModel
from questions.presentation.schemas.question import QuestionTranslations
from users.infrastructure.models import UsersModel
from users.infrastructure.repositories.user_repository import SqlAlchemyUserRepository

_question_translations = TypeAdapter(QuestionTranslations)
logger = logging.getLogger(__name__)
ADMIN_SESSION_TTL = 1800


class QuestionAdmin(ModelView, model=QuestionModel):
    column_list: ClassVar[list[Any]] = [
        QuestionModel.id,
        QuestionModel.question,
        QuestionModel.for_day,
    ]
    form_columns: ClassVar[list[Any]] = [
        QuestionModel.question,
        QuestionModel.translations,
        QuestionModel.for_day,
    ]

    async def on_model_change(
        self,
        data: dict[str, Any],
        model: Any,
        is_created: bool,
        request: Request,
    ) -> None:
        if "translations" in data:
            value = data["translations"]
            data["translations"] = _question_translations.validate_python(
                {} if value is None else value
            )
        async with AsyncSessionLocal() as session:
            existing_question = await session.scalar(
                select(QuestionModel.id).where(
                    QuestionModel.for_day == data["for_day"],
                    QuestionModel.id != getattr(model, "id", None),
                )
            )
        if existing_question is not None:
            raise ValueError(
                f"A question is already scheduled for {data['for_day'].isoformat()}"
            )

    async def after_model_change(
        self, data: dict[str, Any], model: Any, is_created: bool, request: Request
    ) -> None:
        logger.info(
            "admin_question action=%s question_id=%s user_id=%s",
            "create" if is_created else "update",
            model.id,
            request.session.get("user_id"),
        )

    async def after_model_delete(self, model: Any, request: Request) -> None:
        logger.info(
            "admin_question action=delete question_id=%s user_id=%s",
            model.id,
            request.session.get("user_id"),
        )


class AdminAuthentication(AuthenticationBackend):
    def __init__(
        self,
        app: FastAPI,
        settings: Settings | None = None,
        *,
        password_hasher: PasswordHasher | None = None,
    ) -> None:
        self.app = app
        self.settings = settings or get_settings()
        self.password_hasher = password_hasher or Argon2PasswordHasher(
            time_cost=self.settings.argon2_time_cost,
            memory_cost=self.settings.argon2_memory_cost,
            parallelism=self.settings.argon2_parallelism,
        )
        secret = self.settings.jwt_secret_key.get_secret_value().encode()
        self.session_key = hmac.digest(secret, b"sqladmin-session", "sha256")
        super().__init__(
            secret_key=self.session_key.hex(),
            https_only=self.settings.environment == "production",
            same_site="strict",
            session_cookie="olea_admin",
            max_age=ADMIN_SESSION_TTL,
            path="/admin",
        )

    @property
    def redis(self) -> RedisClient:
        return cast(RedisClient, self.app.state.security_redis)

    def _fingerprint(self, user_id: int, password_hash: str) -> str:
        return hmac.digest(
            self.session_key, f"{user_id}\0{password_hash}".encode(), "sha256"
        ).hex()

    async def login(self, request: Request) -> Response | bool:
        if self.settings.environment == "production" and not self._same_origin(request):
            return PlainTextResponse("Invalid request origin", 403)
        limiter = cast(
            RateLimiter | None, getattr(self.app.state, "rate_limiter", None)
        )
        try:
            await enforce_quota(
                self.settings, limiter, "admin_login_global", "", 30, 60
            )
            await enforce_quota(
                self.settings, limiter, "admin_login_ip", client_ip(request), 5, 300
            )
        except HTTPException as exc:
            return PlainTextResponse(exc.detail, exc.status_code, headers=exc.headers)

        form = await request.form()
        email = form.get("username")
        password = form.get("password")
        if (
            not isinstance(email, str)
            or not isinstance(password, str)
            or len(email) > 255
            or len(password) > 128
        ):
            return False

        async with AsyncSessionLocal() as session:
            repository = SqlAlchemyUserRepository(session)
            credentials = await repository.get_credentials_by_email(
                normalize_email(email)
            )
        if (
            credentials is None
            or credentials.user.role != "admin"
            or credentials.hashed_password is None
        ):
            await self.password_hasher.verify_in_thread(
                password, self.settings.dummy_password_hash
            )
            logger.warning("admin_login result=denied")
            return False
        if not await self.password_hasher.verify_in_thread(
            password, credentials.hashed_password
        ):
            logger.warning("admin_login result=denied user_id=%s", credentials.user.id)
            return False

        logout_response = await self.logout(request)
        if isinstance(logout_response, Response):
            return logout_response
        session_id = token_urlsafe(32)
        user_id = credentials.user.id
        stored = await self.redis.set_cached(
            f"{PREFIX}:admin:session:{session_id}",
            self._fingerprint(user_id, credentials.hashed_password),
            ttl_seconds=ADMIN_SESSION_TTL,
        )
        if not stored:
            return PlainTextResponse("Authentication temporarily unavailable", 503)
        request.session.update(user_id=user_id, session_id=session_id)
        logger.info("admin_login result=accepted user_id=%s", user_id)
        return True

    async def logout(self, request: Request) -> Response | bool:
        session_id = request.session.get("session_id")
        if isinstance(session_id, str):
            try:
                await self.redis.cache_command(
                    lambda client: client.delete(f"{PREFIX}:admin:session:{session_id}")
                )
            except CacheUnavailable:
                return PlainTextResponse("Authentication temporarily unavailable", 503)
            logger.info("admin_logout user_id=%s", request.session.get("user_id"))
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> Response | bool:
        user_id = request.session.get("user_id")
        session_id = request.session.get("session_id")
        if not isinstance(user_id, int) or not isinstance(session_id, str):
            return False
        if request.method not in {"GET", "HEAD", "OPTIONS"} and not self._same_origin(
            request
        ):
            return PlainTextResponse("Invalid request origin", 403)
        fingerprint = await self.redis.get_cached(
            f"{PREFIX}:admin:session:{session_id}"
        )
        if fingerprint is None:
            return False

        async with AsyncSessionLocal() as session:
            password_hash = await session.scalar(
                select(UsersModel.hashed_password).where(
                    UsersModel.id == user_id, UsersModel.role == "admin"
                )
            )
        return password_hash is not None and hmac.compare_digest(
            fingerprint, self._fingerprint(user_id, password_hash)
        )

    @staticmethod
    def _same_origin(request: Request) -> bool:
        return request.headers.get("origin") == str(request.base_url).rstrip("/")


def setup_admin(
    app: FastAPI,
    settings: Settings | None = None,
    *,
    password_hasher: PasswordHasher | None = None,
) -> None:
    admin_auth = AdminAuthentication(app, settings, password_hasher=password_hasher)
    admin = Admin(app, engine, authentication_backend=admin_auth)
    admin.add_view(QuestionAdmin)
