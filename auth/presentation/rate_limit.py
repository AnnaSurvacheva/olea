import hmac
from collections.abc import Awaitable, Callable
from ipaddress import IPv6Address, ip_address
from typing import Annotated, Literal, cast

from fastapi import Depends, HTTPException, Request

from auth.domain.email import email_normalization
from auth.presentation.schemas.login_request import LoginRequest
from auth.presentation.schemas.register import RegisterRequest
from core.cache import PREFIX
from core.rate_limit import RateLimiter, RateLimitUnavailable
from core.settings import Settings, get_settings
from observability.metrics import RATE_LIMITED

Scope = Literal["login", "register"]


async def get_rate_limiter(request: Request) -> RateLimiter | None:
    return cast(RateLimiter | None, getattr(request.app.state, "rate_limiter", None))


def _client_ip(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    try:
        ip = ip_address(host)
    except ValueError:
        return host
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    return str(ip)


def rate_limit(
    scope: Scope, limit: Callable[[Settings], int], window: Callable[[Settings], int]
) -> Callable[..., Awaitable[LoginRequest | RegisterRequest]]:
    async def enforce(
        request: Request, settings: Settings, limiter: RateLimiter | None, email: str
    ) -> None:
        # Use the ASGI peer address. Proxy headers are handled only by the server
        # and should be trusted solely from explicitly configured proxies.
        identity = f"{scope}\0{_client_ip(request)}\0{email_normalization(email)}"
        digest = hmac.digest(
            settings.jwt_secret_key.get_secret_value().encode(),
            identity.encode(),
            "sha256",
        ).hex()
        key = f"{PREFIX}:rate:{scope}:{digest}"
        try:
            if limiter is None:
                raise RateLimitUnavailable
            retry_after = await limiter.consume(key, limit(settings), window(settings))
        except RateLimitUnavailable as exc:
            if scope == "login":
                raise HTTPException(
                    status_code=503,
                    detail="Authentication temporarily unavailable",
                    headers={"Retry-After": "5"},
                ) from exc
            fallback: RateLimiter = request.app.state.registration_fallback
            retry_after = await fallback.consume(key, limit(settings), window(settings))
        if retry_after:
            RATE_LIMITED.labels(scope=scope).inc()
            raise HTTPException(
                status_code=429,
                detail="Too many requests",
                headers={"Retry-After": str(retry_after)},
            )

    async def login_body(
        body: LoginRequest,
        request: Request,
        settings: Annotated[Settings, Depends(get_settings)],
        limiter: Annotated[RateLimiter | None, Depends(get_rate_limiter)],
    ) -> LoginRequest:
        await enforce(request, settings, limiter, body.email)
        return body

    async def register_body(
        body: RegisterRequest,
        request: Request,
        settings: Annotated[Settings, Depends(get_settings)],
        limiter: Annotated[RateLimiter | None, Depends(get_rate_limiter)],
    ) -> RegisterRequest:
        await enforce(request, settings, limiter, "")
        return body

    return login_body if scope == "login" else register_body


limit_login = rate_limit(
    "login",
    lambda config: config.auth_login_limit,
    lambda config: config.auth_login_window_seconds,
)
limit_register = rate_limit(
    "register",
    lambda config: config.auth_register_limit,
    lambda config: config.auth_register_window_seconds,
)
