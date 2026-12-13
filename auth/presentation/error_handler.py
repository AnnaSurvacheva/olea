"""Turn domain errors of the auth module into HTTP responses."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from auth.domain.exceptions import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidPasswordResetToken,
    InvalidRefreshToken,
    WeakPassword,
)
from core.http_exceptions import ERROR_CODE_HEADER


def register_auth_error(app: FastAPI) -> None:
    """Teach the application how to answer when a auth error is raised."""

    @app.exception_handler(EmailAlreadyRegistered)
    async def email_already_registered(
        request: Request, error: EmailAlreadyRegistered
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"detail": str(error)},
            headers={ERROR_CODE_HEADER: "email_already_registered"},
        )

    @app.exception_handler(WeakPassword)
    async def weak_password(
        request: Request,
        error: WeakPassword,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            headers={ERROR_CODE_HEADER: "weak_password"},
            content={
                "detail": [
                    {
                        "loc": ["body", "password"],
                        "msg": str(error),
                        "type": "weak_password",
                    }
                ]
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        errors = [
            {
                "loc": item["loc"],
                "msg": item["msg"],
                "type": item["type"],
            }
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(InvalidCredentials)
    async def handle_invalid_credentials(
        request: Request, error: InvalidCredentials
    ) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"detail": str(error)},
            headers={
                "WWW-Authenticate": "Bearer",
                ERROR_CODE_HEADER: "invalid_credentials",
            },
        )

    @app.exception_handler(InvalidRefreshToken)
    async def handle_invalid_refresh_token(
        request: Request,
        error: InvalidRefreshToken,
    ) -> JSONResponse:
        """Return one generic response for every invalid refresh state."""
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid refresh token"},
            headers={
                "WWW-Authenticate": "Bearer",
                ERROR_CODE_HEADER: "invalid_refresh_token",
            },
        )

    @app.exception_handler(InvalidPasswordResetToken)
    async def handle_invalid_password_reset_token(
        request: Request,
        error: InvalidPasswordResetToken,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid password reset token"},
            headers={
                "WWW-Authenticate": "Bearer",
                ERROR_CODE_HEADER: "invalid_reset_token",
            },
        )
