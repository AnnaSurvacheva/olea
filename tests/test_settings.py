import asyncio
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from core.database import create_database_engine
from core.settings import DatabaseSettings, Settings, get_settings
from main import create_app


def isolated_settings(**kwargs: Any) -> Settings:
    return Settings(**{"_env_file": None, **kwargs})


def isolated_database_settings(**kwargs: Any) -> DatabaseSettings:
    return DatabaseSettings(**{"_env_file": None, **kwargs})


@pytest.mark.parametrize("pool_size, max_overflow", [(8, 4), (5, 0)])
async def test_pgbouncer_reuses_api_connections_and_leaves_task_connections_unpooled(
    monkeypatch: pytest.MonkeyPatch,
    pool_size: int,
    max_overflow: int,
) -> None:
    monkeypatch.setenv("DATABASE_POOL_SIZE", str(pool_size))
    monkeypatch.setenv("DATABASE_MAX_OVERFLOW", str(max_overflow))
    settings = isolated_database_settings(database_transaction_pooler=True)
    api = create_database_engine(settings)
    worker = create_database_engine(settings, use_null_pool=True)
    captured: dict[str, Any] = {}

    def record_connection(*args: Any, **kwargs: Any) -> None:
        captured.update(kwargs)
        raise RuntimeError("captured driver options")

    try:
        assert isinstance(api.pool, AsyncAdaptedQueuePool)
        assert api.pool.size() == pool_size
        assert settings.database_max_overflow == max_overflow
        assert isinstance(worker.pool, NullPool)
        for engine in (api, worker):
            captured.clear()
            monkeypatch.setattr(
                engine.sync_engine.dialect, "connect", record_connection
            )
            with pytest.raises(RuntimeError, match="captured driver options"):
                async with engine.connect():
                    pytest.fail("The test must not connect to the database")
            assert captured["statement_cache_size"] == 0
            assert captured["prepared_statement_cache_size"] == 0
            assert captured["timeout"] == 4
    finally:
        await api.dispose()
        await worker.dispose()


def _settings(refresh_token_ttl_days: int = 30) -> Settings:
    return Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        dummy_password_hash="dummy-hash",
        refresh_token_ttl_days=refresh_token_ttl_days,
    )


async def test_request_settings_are_isolated_without_dependency_overrides() -> None:
    async def read_settings(app: FastAPI) -> int:
        @app.get("/settings-test")
        async def endpoint(settings: Annotated[Settings, Depends(get_settings)]) -> int:
            await asyncio.sleep(0)
            assert settings is get_settings()
            return settings.refresh_token_ttl_days

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return int((await client.get("/settings-test")).json())

    first = create_app(_settings(refresh_token_ttl_days=2))
    second = create_app(_settings(refresh_token_ttl_days=3))
    original_ttl = get_settings().refresh_token_ttl_days
    assert not first.dependency_overrides
    assert not second.dependency_overrides
    assert await asyncio.gather(read_settings(first), read_settings(second)) == [2, 3]
    assert get_settings().refresh_token_ttl_days == original_ttl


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


@pytest.mark.parametrize(
    "field", ["jwt_access_signing_key", "jwt_access_verification_key"]
)
def test_production_rejects_weak_access_rotation_keys(field: str) -> None:
    with pytest.raises(ValidationError, match="random JWT key"):
        isolated_settings(
            environment="production",
            jwt_secret_key=SecretStr("c8d03ab7e1394f25b603ca8e7d629f51b5a9c284"),
            dummy_password_hash="dummy",
            **{field: SecretStr("weak")},
        )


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
