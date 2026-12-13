"""Transport protections must also cover requests that never reach a route."""

import logging
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from starlette.responses import Response
from starlette.types import Message

from auth.domain.entities.login_result import LoginResult
from auth.presentation.dependencies import get_login_user
from auth.presentation.rate_limit import get_rate_limiter
from core.database import get_session
from core.middleware import RequestBodyLimitMiddleware
from core.settings import Settings
from main import create_app
from tests.auth.conftest import unlimited_rate_limiter


def security_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "jwt_secret_key": SecretStr("development-key-for-api-tests-123456"),
        "dummy_password_hash": "dummy-hash",
        "cors_allowed_origins": ["http://localhost:3000"],
        "cors_allow_credentials": True,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def security_app() -> FastAPI:
    app = create_app(security_settings())

    async def session() -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace()

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_rate_limiter] = unlimited_rate_limiter
    return app


@pytest.mark.parametrize(
    "origin,allowed",
    [
        ("http://localhost:3000", True),
        ("https://evil.example", False),
    ],
)
async def test_preflight_uses_explicit_origin_list(
    security_app: FastAPI, origin: str, allowed: bool
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=security_app), base_url="http://test"
    ) as client:
        response = await client.options(
            "/auth/login",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            },
        )
    assert response.status_code == (200 if allowed else 400)
    assert response.headers.get("access-control-allow-origin") == (
        origin if allowed else None
    )
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_entries_preflight_allows_idempotency_key(security_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=security_app), base_url="http://test"
    ) as client:
        response = await client.options(
            "/entries",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": (
                    "Authorization, Content-Type, Idempotency-Key"
                ),
            },
        )
    assert response.status_code == 200
    assert "idempotency-key" in response.headers["access-control-allow-headers"].lower()


@pytest.mark.parametrize(
    "header,value",
    [
        ("Access-Control-Request-Method", "PUT"),
        ("Access-Control-Request-Headers", "X-Unsafe-Header"),
    ],
)
async def test_preflight_rejects_unlisted_method_or_header(
    security_app: FastAPI, header: str, value: str
) -> None:
    headers = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "POST",
    }
    headers[header] = value
    async with AsyncClient(
        transport=ASGITransport(app=security_app), base_url="http://test"
    ) as client:
        assert (await client.options("/auth/login", headers=headers)).status_code == 400


@pytest.mark.parametrize(
    "path,expected",
    [("/missing", 404), ("/auth/login", 422), ("/fail", 500), ("/headers", 200)],
)
async def test_headers_cover_success_validation_and_unhandled_errors(
    security_app: FastAPI, path: str, expected: int
) -> None:
    @security_app.get("/fail")
    async def fail() -> None:
        raise RuntimeError("internal error containing private-password-value")

    @security_app.get("/headers")
    async def headers() -> Response:
        return Response(headers={"Server": "framework/version", "X-Powered-By": "x"})

    async with AsyncClient(
        transport=ASGITransport(app=security_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.request(
            "POST" if path == "/auth/login" else "GET",
            path,
            headers={"Origin": "http://localhost:3000"},
        )
    assert response.status_code == expected
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "server" not in response.headers
    assert "x-powered-by" not in response.headers
    assert "strict-transport-security" not in response.headers
    assert len(response.headers["x-request-id"]) == 32
    assert response.headers.get("x-error-code") == {
        404: "not_found",
        422: "invalid_request",
        500: "internal_error",
    }.get(expected)


async def test_production_enables_hsts() -> None:
    app = create_app(
        security_settings(
            environment="production",
            cors_allowed_origins=["https://app.example"],
            jwt_secret_key=SecretStr("0b76c39d82f451a7e6ab35d982f1cd8af94c2d0a"),
            password_reset_url="https://app.example/reset",
            email_delivery="smtp",
            smtp_host="smtp.example",
            smtp_starttls=True,
            smtp_from_email="no-reply@example.com",
        )
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as client:
        response = await client.get("/missing")
    assert response.headers["strict-transport-security"] == "max-age=31536000"


@pytest.mark.parametrize(
    "chunks,length,status",
    [
        ([b"abc", b"de"], None, 200),
        ([b"abc", b"def"], None, 413),
        ([b"abc", b"def"], b"3", 413),
        ([b"abc", b"def"], b"6", 413),
        ([b"abc"], b"1000000000000000000000000000000", 413),
        ([b"abc"], b"-1", 400),
    ],
)
async def test_body_limit_checks_actual_stream_before_app(
    chunks: list[bytes], length: bytes | None, status: int
) -> None:
    called = False
    messages: list[Message] = []
    pending = [
        {"type": "http.request", "body": chunk, "more_body": i < len(chunks) - 1}
        for i, chunk in enumerate(chunks)
    ]

    async def app(scope, receive, send) -> None:
        nonlocal called
        called = True
        request = Request(scope, receive)
        assert await request.body() == b"".join(chunks)
        await Response()(scope, receive, send)

    async def receive() -> Message:
        return pending.pop(0)  # type: ignore[return-value]

    async def send(message: Message) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": ([(b"content-length", length)] if length is not None else []),
    }
    await RequestBodyLimitMiddleware(app, max_bytes=5)(scope, receive, send)
    assert messages[0]["status"] == status
    assert called == (status == 200)


async def test_oversized_request_has_cors_and_security_headers() -> None:
    app = create_app(security_settings(max_request_body_bytes=10))

    async def chunks() -> AsyncIterator[bytes]:
        yield b"a" * 6
        yield b"b" * 6

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/auth/login", content=chunks(), headers={"Origin": "http://localhost:3000"}
        )
    assert response.status_code == 413
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "path,body",
    [
        ("/auth/login", {"email": "a@example.com", "password": "X" * 129}),
        (
            "/auth/register",
            {"email": "a@example.com", "password": "Pass12345", "timezone": "x" * 65},
        ),
        ("/auth/refresh", {"refresh_token": "x" * 513}),
        (
            "/auth/password-reset/confirm",
            {"token": "x" * 513, "new_password": "Pass12345"},
        ),
        (
            "/auth/password-reset/confirm",
            {"token": "opaque", "new_password": "x" * 129},
        ),
        ("/auth/password-reset/request", {"email": "a" * 255 + "@example.com"}),
    ],
)
async def test_oversized_fields_are_rejected_without_echoing_inputs(
    security_app: FastAPI, path: str, body: dict[str, str]
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=security_app), base_url="http://test"
    ) as client:
        response = await client.post(path, json=body)
    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "offset=10001"])
async def test_pagination_rejects_excessive_bounds(
    security_app: FastAPI, query: str
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=security_app), base_url="http://test"
    ) as client:
        assert (await client.get(f"/questions/list?{query}")).status_code == 422


async def test_token_responses_are_not_cached_and_request_logs_omit_secrets(
    security_app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    class Login:
        async def execute(self, email: str, password: str) -> LoginResult:
            return LoginResult("private-access-value", "private-refresh-value", 60)

    security_app.dependency_overrides[get_login_user] = Login
    with caplog.at_level(logging.INFO, logger="main"):
        async with AsyncClient(
            transport=ASGITransport(app=security_app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/auth/login?token=query-secret",
                json={"email": "a@example.com", "password": "PrivatePass123"},
                headers={"Authorization": "Bearer header-secret"},
            )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    logs = " ".join(
        record.getMessage() for record in caplog.records if record.name == "main"
    )
    assert logs
    for secret in (
        "private-access-value",
        "private-refresh-value",
        "query-secret",
        "PrivatePass123",
        "header-secret",
    ):
        assert secret not in logs


async def test_unhandled_exception_never_logs_its_sensitive_message(
    security_app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    @security_app.get("/fail-with-secret")
    async def fail() -> None:
        raise RuntimeError("private-exception-token")

    with caplog.at_level(logging.ERROR):
        async with AsyncClient(
            transport=ASGITransport(app=security_app), base_url="http://test"
        ) as client:
            response = await client.get("/fail-with-secret")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "private-exception-token" not in caplog.text + response.text
