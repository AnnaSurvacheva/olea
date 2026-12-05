from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from core.settings import DatabaseSettings, Settings


def isolated_settings(**kwargs: Any) -> Settings:
    return Settings(**{"_env_file": None, **kwargs})


def isolated_database_settings(**kwargs: Any) -> DatabaseSettings:
    return DatabaseSettings(**{"_env_file": None, **kwargs})


def _settings(refresh_token_ttl_days: int = 30) -> Settings:
    return Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        dummy_password_hash="dummy-hash",
        refresh_token_ttl_days=refresh_token_ttl_days,
    )


def test_refresh_token_ttl_defaults_to_30_days() -> None:
    assert _settings().refresh_token_ttl_days == 30


def test_refresh_token_ttl_can_be_configured() -> None:
    assert _settings(refresh_token_ttl_days=7).refresh_token_ttl_days == 7


def test_refresh_token_ttl_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        _settings(refresh_token_ttl_days=0)


def test_revoked_refresh_token_retention_defaults_to_30_days() -> None:
    assert _settings().revoked_refresh_token_retention_days == 30


def test_revoked_refresh_token_retention_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(
            jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
            dummy_password_hash="dummy-hash",
            revoked_refresh_token_retention_days=0,
        )


def test_password_reset_token_ttl_defaults_to_30_minutes() -> None:
    assert _settings().password_reset_token_ttl_minutes == 30


def test_password_reset_token_ttl_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(
            jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
            dummy_password_hash="dummy-hash",
            password_reset_token_ttl_minutes=0,
        )


@pytest.mark.parametrize("credentials", [True, False])
def test_cors_never_accepts_wildcard_origins(credentials: bool) -> None:
    with pytest.raises(ValidationError, match="explicit HTTP"):
        isolated_settings(
            jwt_secret_key=SecretStr("development"),
            dummy_password_hash="dummy",
            cors_allowed_origins=["*"],
            cors_allow_credentials=credentials,
        )


@pytest.mark.parametrize(
    "secret",
    [
        "secret",
        "change-me",
        "replace-this-with-a-random-secret",
        "x" * 64,
        "test-secret-for-unit-tests-32-bytes",
    ],
)
def test_production_rejects_default_or_weak_jwt_secrets(secret: str) -> None:
    with pytest.raises(ValidationError, match="random JWT key") as error:
        isolated_settings(
            environment="production",
            jwt_secret_key=SecretStr(secret),
            dummy_password_hash="dummy",
        )
    assert secret not in str(error.value)


def test_secret_representations_do_not_expose_values() -> None:
    settings = isolated_settings(
        jwt_secret_key=SecretStr("private-jwt-value"),
        dummy_password_hash="dummy",
        smtp_password=SecretStr("private-smtp-value"),
    )
    database = isolated_database_settings(
        database_url=SecretStr(
            "postgresql+asyncpg://user:private-db-value@localhost/db"
        ),
    )
    for value in ("private-jwt-value", "private-smtp-value", "private-db-value"):
        assert value not in repr(settings) + repr(database)
        assert value not in settings.model_dump_json() + database.model_dump_json()


def test_production_requires_real_email_delivery_and_https_reset_url() -> None:
    kwargs: dict[str, Any] = dict(
        _env_file=None,
        environment="production",
        jwt_secret_key=SecretStr("c8d03ab7e1394f25b603ca8e7d629f51b5a9c284"),
        dummy_password_hash="dummy",
    )
    with pytest.raises(ValidationError, match="HTTPS"):
        isolated_settings(**kwargs)
    with pytest.raises(ValidationError, match="SMTP"):
        isolated_settings(**kwargs, password_reset_url="https://example.com/reset")
