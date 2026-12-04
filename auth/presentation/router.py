import logging
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, BackgroundTasks, Depends, status

from auth.domain.ports import PasswordResetEmailSender
from auth.presentation.dependencies import (
    get_login_user,
    get_logout,
    get_password_reset_email_sender,
    get_refresh_session,
    get_register_user,
    get_request_password_reset,
    get_reset_password,
)
from auth.presentation.rate_limit import limit_login, limit_register
from auth.presentation.schemas.login_request import LoginRequest
from auth.presentation.schemas.password_reset import (
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    PasswordResetResponse,
)
from auth.presentation.schemas.refresh_request import RefreshRequest
from auth.presentation.schemas.register import RegisterRequest, RegisterResponse
from auth.presentation.schemas.token_response import TokenResponse
from auth.use_cases.login_user import LoginUser
from auth.use_cases.logout import Logout
from auth.use_cases.refresh_session import RefreshSession
from auth.use_cases.register_user import RegisterUser
from auth.use_cases.request_password_reset import RequestPasswordReset
from auth.use_cases.reset_password import ResetPassword
from core.settings import Settings, get_settings

router = APIRouter(prefix="/auth", tags=["Auth"])
logger = logging.getLogger(__name__)


async def deliver_reset_email(
    sender: PasswordResetEmailSender, email: str, reset_url: str
) -> None:
    try:
        await sender.send_password_reset(email, reset_url)
    except Exception:
        # Background delivery failures must not reveal account existence or
        # include an SMTP exception containing credentials or the reset URL.
        logger.error("Password reset email delivery failed")


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        429: {"description": "Registration rate limit exceeded"},
        503: {"description": "Registration limiter unavailable"},
    },
)
async def register(
    body: Annotated[RegisterRequest, Depends(limit_register)],
    use_case: Annotated[RegisterUser, Depends(get_register_user)],
) -> RegisterResponse:
    user = await use_case.execute(
        email=body.email,
        password=body.password,
        timezone=body.timezone,
    )
    return RegisterResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    responses={
        429: {"description": "Login rate limit exceeded"},
        503: {"description": "Login limiter unavailable"},
    },
)
async def login(
    body: Annotated[LoginRequest, Depends(limit_login)],
    use_case: Annotated[LoginUser, Depends(get_login_user)],
) -> TokenResponse:
    result = await use_case.execute(
        email=body.email,
        password=body.password,
    )
    return TokenResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
    )


@router.post("/refresh", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def refresh(
    body: RefreshRequest,
    use_case: Annotated[RefreshSession, Depends(get_refresh_session)],
) -> TokenResponse:
    """Rotate a refresh token and return the replacement token pair."""
    result = await use_case.execute(body.refresh_token.get_secret_value())
    return TokenResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
    )


@router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(
    body: RefreshRequest,
    use_case: Annotated[Logout, Depends(get_logout)],
) -> dict[str, str]:
    """Revoke the token family and return the same response on repeated calls."""
    await use_case.execute(body.refresh_token.get_secret_value())
    return {"detail": "Logged out"}


@router.post(
    "/password-reset/request",
    response_model=PasswordResetResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_password_reset(
    body: PasswordResetRequest,
    background_tasks: BackgroundTasks,
    use_case: Annotated[RequestPasswordReset, Depends(get_request_password_reset)],
    email_sender: Annotated[
        PasswordResetEmailSender,
        Depends(get_password_reset_email_sender),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PasswordResetResponse:
    delivery = await use_case.execute(str(body.email))
    if delivery is not None:
        url_parts = urlsplit(settings.password_reset_url)
        query = urlencode(
            [*parse_qsl(url_parts.query), ("token", delivery.plain_token)]
        )
        reset_url = urlunsplit(
            (
                url_parts.scheme,
                url_parts.netloc,
                url_parts.path,
                query,
                url_parts.fragment,
            )
        )
        background_tasks.add_task(
            deliver_reset_email,
            email_sender,
            delivery.email,
            reset_url,
        )

    return PasswordResetResponse(
        detail="If the account exists, password reset instructions have been sent."
    )


@router.post(
    "/password-reset/confirm",
    response_model=PasswordResetResponse,
    status_code=status.HTTP_200_OK,
)
async def confirm_password_reset(
    body: PasswordResetConfirmRequest,
    use_case: Annotated[ResetPassword, Depends(get_reset_password)],
) -> PasswordResetResponse:
    await use_case.execute(
        body.token.get_secret_value(),
        body.new_password,
    )
    return PasswordResetResponse(detail="Password has been reset")
