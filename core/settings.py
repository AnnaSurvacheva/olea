"""Application settings loaded from the environment."""

from contextvars import ContextVar
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from auth.domain.telegram import MAX_INIT_DATA_AGE_SECONDS
from notifications.domain import PushResult


class DatabaseSettings(BaseSettings):
    """Database connection configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr = SecretStr(
        "postgresql+asyncpg://localhost:5432/reflection_db"
    )
    database_transaction_pooler: bool = False
    database_pool_size: int = Field(default=8, ge=1)
    database_max_overflow: int = Field(default=4, ge=0)
    database_pool_timeout: float = Field(default=2, gt=0, le=30)


class Settings(BaseSettings):
    """Runtime configuration. Argon2id parameters can change without code edits."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    sentry_dsn: SecretStr = SecretStr("")
    sentry_environment: Literal["local", "staging", "production"] | None = None
    sentry_release: str | None = None
    sentry_traces_sample_rate: float | None = Field(default=None, ge=0, le=1)
    sentry_smoke_enabled: bool = False

    argon2_time_cost: int = Field(default=2, gt=0)
    argon2_memory_cost: int = Field(default=65536, ge=8192)
    argon2_parallelism: int = Field(default=1, gt=0)
    argon2_max_concurrency: int = Field(default=1, ge=1, le=32)

    jwt_secret_key: SecretStr
    jwt_access_signing_key: SecretStr | None = None
    jwt_access_verification_key: SecretStr | None = None
    jwt_issuer: str = "ai-psychologist-backend"
    access_token_ttl_minutes: int = Field(default=15, gt=0)
    refresh_token_ttl_days: int = Field(default=30, gt=0)
    revoked_refresh_token_retention_days: int = Field(default=30, gt=0)
    password_reset_token_ttl_minutes: int = Field(default=30, gt=0)
    password_reset_url: str = "http://localhost:3000/reset-password"

    telegram_bot_token: SecretStr | None = None
    telegram_init_data_max_age_seconds: int = Field(
        default=300, ge=30, le=MAX_INIT_DATA_AGE_SECONDS
    )

    dummy_password_hash: str

    smtp_host: str | None = None
    smtp_port: int = Field(default=587, gt=0, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_email: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "MAIL_FROM", "SMTP_FROM_EMAIL", "smtp_from_email"
        ),
    )
    mail_web_url: str | None = None
    smtp_starttls: bool = True
    email_delivery: Literal["stub", "smtp"] = "stub"

    cors_allowed_origins: list[str] = Field(default_factory=list, max_length=50)
    cors_allow_credentials: bool = False
    max_request_body_bytes: int = Field(default=1_048_576, gt=0, le=16_777_216)

    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    redis_security_url: SecretStr | None = None
    celery_broker_url: SecretStr = SecretStr("redis://localhost:6379/1")
    celery_result_backend: SecretStr = SecretStr("redis://localhost:6379/2")
    reminder_tick_seconds: int = Field(default=60, ge=1, le=3600)
    reminder_stale_after_seconds: int = Field(default=90, ge=1, le=7200)
    reminder_default_hour: int = Field(default=20, ge=0, le=23)
    token_cleanup_hour_utc: int = Field(default=3, ge=0, le=23)
    token_cleanup_minute_utc: int = Field(default=0, ge=0, le=59)
    worker_ping_interval_seconds: int = Field(default=300, ge=1, le=3600)
    push_provider: Literal["logging"] = "logging"
    push_logging_result: PushResult = PushResult.DELIVERED
    push_outbox_interval_seconds: int = Field(default=10, ge=1, le=3600)
    apns_team_id: str | None = None
    apns_key_id: str | None = None
    apns_topic: str | None = None
    apns_private_key_path: str | None = None
    redis_max_connections: int = Field(default=16, ge=1, le=128)
    redis_socket_timeout: float = Field(default=0.35, ge=0.05, le=5)
    redis_socket_connect_timeout: float = Field(default=0.25, ge=0.05, le=5)
    redis_health_check_interval: int = Field(default=30, ge=1, le=300)
    redis_circuit_breaker_seconds: float = Field(default=5, ge=0.1, le=60)
    readiness_timeout_seconds: float = Field(default=0.75, ge=0.05, le=2)
    cache_question_max_ttl_seconds: int = Field(default=90_000, ge=1, le=90_000)
    cache_profile_ttl_seconds: int = Field(default=120, ge=1, le=900)
    cache_mood_ttl_seconds: int = Field(default=300, ge=1, le=1800)
    cache_lock_ttl_seconds: int = Field(default=3, ge=1, le=15)
    cache_wait_seconds: float = Field(default=0.2, ge=0.025, le=0.75)
    auth_login_limit: int = Field(default=5, ge=1, le=100)
    auth_login_window_seconds: int = Field(default=60, ge=1, le=3600)
    auth_register_limit: int = Field(default=5, ge=1, le=100)
    auth_register_window_seconds: int = Field(default=300, ge=1, le=3600)

    @property
    def sentry_deployment(self) -> Literal["local", "staging", "production"]:
        if self.sentry_environment is not None:
            return self.sentry_environment
        return "production" if self.environment == "production" else "local"

    @property
    def sentry_smoke_allowed(self) -> bool:
        return (
            self.sentry_smoke_enabled
            and self.environment != "production"
            and self.sentry_deployment != "production"
        )

    @field_validator(
        "redis_url", "redis_security_url", "celery_broker_url", "celery_result_backend"
    )
    @classmethod
    def validate_redis_url(cls, url: SecretStr | None) -> SecretStr | None:
        if url is None:
            return None
        raw = url.get_secret_value()
        message = "Redis URL must use redis:// or rediss:// with host and optional DB"
        try:
            parsed = urlsplit(raw)
            port = parsed.port
            db = parsed.path.removeprefix("/")
            if (
                parsed.scheme not in {"redis", "rediss"}
                or not parsed.hostname
                or (port is not None and port < 1)
                or "?" in raw
                or "#" in raw
                or any(char.isspace() for char in raw)
                or (db and (not db.isascii() or not db.isdecimal() or len(db) > 9))
            ):
                raise ValueError
        except ValueError:
            raise ValueError(message) from None
        return url

    @model_validator(mode="after")
    def validate_security_configuration(self) -> Self:
        for origin in self.cors_allowed_origins:
            parts = urlsplit(origin)
            if (
                parts.scheme not in {"http", "https"}
                or not parts.hostname
                or parts.path
                or parts.query
                or parts.fragment
                or parts.username
                or parts.password
                or "*" in origin
            ):
                raise ValueError("CORS origins must be explicit HTTP(S) origins")
        reset_url = urlsplit(self.password_reset_url)
        if (
            reset_url.scheme not in {"http", "https"}
            or not reset_url.hostname
            or reset_url.username
            or reset_url.password
            or reset_url.query
            or reset_url.fragment
        ):
            raise ValueError("Password reset URL must be a trusted HTTP(S) URL")
        if self.mail_web_url:
            web_url = urlsplit(self.mail_web_url)
            if (
                web_url.scheme not in {"http", "https"}
                or not web_url.hostname
                or web_url.username
                or web_url.password
                or web_url.query
                or web_url.fragment
                or (self.environment == "production" and web_url.scheme != "https")
            ):
                raise ValueError("Mail web URL must be a trusted web URL")
        if self.environment == "production":
            if any(
                urlsplit(origin).scheme != "https"
                for origin in self.cors_allowed_origins
            ):
                raise ValueError("Production CORS origins require HTTPS")
            for key in (
                self.jwt_secret_key,
                self.jwt_access_signing_key,
                self.jwt_access_verification_key,
            ):
                if key is None:
                    continue
                secret = key.get_secret_value()
                if (
                    len(secret.encode()) < 32
                    or len(set(secret)) < 8
                    or any(
                        word in secret.lower()
                        for word in (
                            "replace",
                            "change",
                            "default",
                            "example",
                            "test",
                            "secret",
                        )
                    )
                ):
                    raise ValueError("Production requires a unique random JWT key")
            if reset_url.scheme != "https":
                raise ValueError("Production password reset URL requires HTTPS")
            if (
                self.email_delivery != "smtp"
                or not self.smtp_host
                or not self.smtp_from_email
                or not self.smtp_starttls
            ):
                raise ValueError("Production requires SMTP delivery with TLS")
        return self


request_settings: ContextVar[Settings | None] = ContextVar(
    "request_settings", default=None
)


def get_settings() -> Settings:
    """Return the current app settings or load them outside an HTTP request."""
    settings = request_settings.get()
    if settings is not None:
        return settings
    return Settings()  # type: ignore[call-arg]
