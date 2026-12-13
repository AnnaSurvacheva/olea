from typing import Annotated

from fastapi import APIRouter, Depends, status

from auth.presentation.dependencies import (
    get_login_user,
    get_logout,
    get_refresh_session,
    get_register_user,
    get_request_password_reset,
    get_reset_password,
)
from auth.presentation.rate_limit import (
    limit_login,
    limit_password_reset_confirm,
    limit_password_reset_request,
    limit_register,
)
from auth.presentation.schemas.login_request import LoginRequest
from auth.presentation.schemas.password_reset import (
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    PasswordResetResponse,
)
from auth.presentation.schemas.refresh_request import RefreshRequest
from auth.presentation.schemas.register import RegisterRequest, RegisterResponse
from auth.presentation.schemas.token_response import TokenResponse
from auth.presentation.telegram import router as telegram_router
from auth.use_cases.login_user import LoginUser
from auth.use_cases.logout import Logout
from auth.use_cases.refresh_session import RefreshSession
from auth.use_cases.register_user import RegisterUser
from auth.use_cases.request_password_reset import RequestPasswordReset
from auth.use_cases.reset_password import ResetPassword

router = APIRouter(prefix="/auth", tags=["Auth"])
router.include_router(telegram_router)


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        429: {"description": "Registration rate limit exceeded"},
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
        display_name=body.display_name,
        locale=body.locale,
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
    responses={
        429: {"description": "Rate limit exceeded"},
        503: {"description": "Limiter unavailable"},
    },
)
async def request_password_reset(
    body: Annotated[PasswordResetRequest, Depends(limit_password_reset_request)],
    use_case: Annotated[RequestPasswordReset, Depends(get_request_password_reset)],
) -> PasswordResetResponse:
    await use_case.execute(str(body.email))

    return PasswordResetResponse(
        detail="If the account exists, password reset instructions will be sent."
    )


@router.post(
    "/password-reset/confirm",
    response_model=PasswordResetResponse,
    status_code=status.HTTP_200_OK,
    responses={
        429: {"description": "Rate limit exceeded"},
        503: {"description": "Limiter unavailable"},
    },
)
async def confirm_password_reset(
    body: Annotated[PasswordResetConfirmRequest, Depends(limit_password_reset_confirm)],
    use_case: Annotated[ResetPassword, Depends(get_reset_password)],
) -> PasswordResetResponse:
    await use_case.execute(
        body.token.get_secret_value(),
        body.new_password,
    )
    return PasswordResetResponse(detail="Password has been reset")
