"""Transport limits and response headers, including unhandled error responses."""

from uuid import uuid4

from fastapi import FastAPI
from sentry_sdk import Client, isolation_scope
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Lifespan, Message, Receive, Scope, Send

from core.http_exceptions import ERROR_CODE_HEADER, HTTP_ERROR_CODES, REQUEST_ID_HEADER
from core.logging_config import request_id
from core.settings import Settings, request_settings
from observability.http import HttpMetricsMiddleware


class RequestBodyLimitMiddleware:
    """Buffer at most the configured limit before invoking any application code."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        lengths = [v for k, v in scope["headers"] if k.lower() == b"content-length"]
        if lengths:
            if len(lengths) != 1 or not lengths[0].isdigit():
                await JSONResponse({"detail": "Invalid Content-Length"}, 400)(
                    scope, receive, send
                )
                return
            # Compare decimal strings without parsing an unbounded integer.
            value = lengths[0].lstrip(b"0") or b"0"
            limit = str(self.max_bytes).encode()
            if len(value) > len(limit) or (len(value) == len(limit) and value > limit):
                await self.reject(scope, receive, send)
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.max_bytes:
                await self.reject(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def reject(scope: Scope, receive: Receive, send: Send) -> None:
        await JSONResponse({"detail": "Request body too large"}, 413)(
            scope, receive, send
        )


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, production: bool) -> None:
        self.app = app
        self.production = production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def secure_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name in ("server", "x-powered-by"):
                    if name in headers:
                        del headers[name]
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                if self.production:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                path = scope.get("path", "").rstrip("/")
                if path in {"/entries", "/mood", "/questions/today"} or path.startswith(
                    ("/auth/", "/users/", "/admin", "/entries/", "/mood/", "/devices/")
                ):
                    headers["Cache-Control"] = "no-store"
                await send(message)
            else:
                await send(message)

        await self.app(scope, receive, secure_send)


class SecureFastAPI(FastAPI):
    """Keep protections outside ServerErrorMiddleware and its 500 responses."""

    def __init__(
        self,
        settings: Settings,
        *,
        lifespan: Lifespan[FastAPI] | None = None,
        sentry_client: Client | None = None,
    ) -> None:
        super().__init__(lifespan=lifespan)
        self.security_settings = settings
        self.sentry_client = sentry_client

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await super().__call__(scope, receive, send)
            return

        correlation_id = uuid4().hex

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = correlation_id
                status = message["status"]
                if status >= 400 and ERROR_CODE_HEADER not in headers:
                    fallback = "server_error" if status >= 500 else "request_error"
                    headers[ERROR_CODE_HEADER] = HTTP_ERROR_CODES.get(status, fallback)
            await send(message)

        token = request_id.set(correlation_id)
        settings_token = request_settings.set(self.security_settings)
        try:
            if self.sentry_client is None:
                await super().__call__(scope, receive, send_with_request_id)
            else:
                with isolation_scope() as sentry_scope:
                    sentry_scope.set_client(self.sentry_client)
                    sentry_scope.set_tag("request_id", correlation_id)
                    await super().__call__(scope, receive, send_with_request_id)
        finally:
            request_settings.reset(settings_token)
            request_id.reset(token)

    def build_middleware_stack(self) -> ASGIApp:
        settings = self.security_settings
        app = RequestBodyLimitMiddleware(
            super().build_middleware_stack(), settings.max_request_body_bytes
        )
        cors = CORSMiddleware(
            app,
            allow_origins=settings.cors_allowed_origins,
            allow_credentials=settings.cors_allow_credentials,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
            expose_headers=["Retry-After", ERROR_CODE_HEADER, REQUEST_ID_HEADER],
            max_age=600,
        )
        return HttpMetricsMiddleware(
            SecurityHeadersMiddleware(cors, settings.environment == "production")
        )
