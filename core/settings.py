"""Application settings loaded from the environment."""

from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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


class Settings(BaseSettings):
    """Runtime configuration. Argon2id parameters can change without code edits."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    argon2_time_cost: int = Field(default=2, gt=0)
    argon2_memory_cost: int = Field(default=65536, ge=8192)
    argon2_parallelism: int = Field(default=1, gt=0)

    jwt_secret_key: SecretStr
    jwt_issuer: str = "ai-psychologist-backend"
    access_token_ttl_minutes: int = Field(default=15, gt=0)
    refresh_token_ttl_days: int = Field(default=30, gt=0)
    revoked_refresh_token_retention_days: int = Field(default=30, gt=0)
    password_reset_token_ttl_minutes: int = Field(default=30, gt=0)
    password_reset_url: str = "http://localhost:3000/reset-password"

    dummy_password_hash: str

    smtp_host: str | None = None
    smtp_port: int = Field(default=587, gt=0)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_email: str | None = None
    smtp_starttls: bool = True
    email_delivery: Literal["stub", "smtp"] = "stub"

    cors_allowed_origins: list[str] = Field(default_factory=list, max_length=50)
    cors_allow_credentials: bool = False
    max_request_body_bytes: int = Field(default=1_048_576, gt=0, le=16_777_216)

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
        if self.environment == "production":
            secret = self.jwt_secret_key.get_secret_value()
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


def get_settings() -> Settings:
    """Build settings from environment variables and optional .env file."""
    return Settings()  # type: ignore[call-arg]
