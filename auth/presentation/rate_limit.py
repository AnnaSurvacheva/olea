import hmac
from ipaddress import IPv6Address, ip_address
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request

from auth.domain.email import email_normalization
from auth.presentation.schemas.login_request import LoginRequest
from auth.presentation.schemas.password_reset import (
    PasswordResetConfirmRequest,
    PasswordResetRequest,
)
from auth.presentation.schemas.register import RegisterRequest
from core.cache import PREFIX
from core.rate_limit import RateLimiter, RateLimitUnavailable
from core.settings import Settings, get_settings
from observability.metrics import RATE_LIMITED


async def get_rate_limiter(request: Request) -> RateLimiter | None:
    return cast(RateLimiter | None, getattr(request.app.state, "rate_limiter", None))


def client_ip(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    try:
        ip = ip_address(host)
    except ValueError:
        return host
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    return str(ip)


async def enforce_quota(
    settings: Settings,
    limiter: RateLimiter | None,
    scope: str,
    identity: str,
    limit: int,
    window: int,
    *,
    fallback: RateLimiter | None = None,
) -> None:
    digest = hmac.digest(
        settings.jwt_secret_key.get_secret_value().encode(),
        f"{scope}\0{identity}".encode(),
        "sha256",
    ).hex()
    key = f"{PREFIX}:rate:{scope}:{digest}"
    try:
        if limiter is None:
            raise RateLimitUnavailable
        retry_after = await limiter.consume(key, limit, window)
    except RateLimitUnavailable as exc:
        if fallback is None:
            raise HTTPException(
                status_code=503,
                detail="Authentication temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        retry_after = await fallback.consume(key, limit, window)
    if retry_after:
        RATE_LIMITED.labels(scope=scope).inc()
        raise HTTPException(
            status_code=429,
            detail="Too many requests",
            headers={"Retry-After": str(retry_after)},
        )


RateSettings = Annotated[Settings, Depends(get_settings)]
SharedLimiter = Annotated[RateLimiter | None, Depends(get_rate_limiter)]


async def limit_login(
    body: LoginRequest, request: Request, settings: RateSettings, limiter: SharedLimiter
) -> LoginRequest:
    ip = client_ip(request)
    email = email_normalization(body.email)
    window = settings.auth_login_window_seconds
    await enforce_quota(settings, limiter, "login_ip", ip, 40, window)
    await enforce_quota(
        settings, limiter, "login", f"{ip}\0{email}", settings.auth_login_limit, window
    )
    await enforce_quota(settings, limiter, "login_account", email, 30, window)
    return body


async def limit_register(
    body: RegisterRequest,
    request: Request,
    settings: RateSettings,
    limiter: SharedLimiter,
) -> RegisterRequest:
    await enforce_quota(
        settings,
        limiter,
        "register",
        client_ip(request),
        settings.auth_register_limit,
        settings.auth_register_window_seconds,
        fallback=request.app.state.registration_fallback,
    )
    return body


async def limit_password_reset_request(
    body: PasswordResetRequest,
    request: Request,
    settings: RateSettings,
    limiter: SharedLimiter,
) -> PasswordResetRequest:
    await enforce_quota(
        settings, limiter, "reset_request_ip", client_ip(request), 10, 60
    )
    await enforce_quota(
        settings,
        limiter,
        "reset_request_account",
        email_normalization(body.email),
        3,
        900,
    )
    await enforce_quota(settings, limiter, "reset_request_global", "", 120, 60)
    return body


async def limit_password_reset_confirm(
    body: PasswordResetConfirmRequest,
    request: Request,
    settings: RateSettings,
    limiter: SharedLimiter,
) -> PasswordResetConfirmRequest:
    await enforce_quota(
        settings, limiter, "reset_confirm_ip", client_ip(request), 15, 60
    )
    await enforce_quota(
        settings, limiter, "reset_confirm_token", body.token.get_secret_value(), 5, 900
    )
    return body
