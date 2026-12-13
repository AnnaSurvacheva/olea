"""Reusable HTTP exception factories."""

from fastapi import HTTPException, status

ERROR_CODE_HEADER = "X-Error-Code"
REQUEST_ID_HEADER = "X-Request-ID"
HTTP_ERROR_CODES = {
    400: "bad_request",
    401: "authentication_required",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "request_too_large",
    415: "unsupported_media_type",
    422: "invalid_request",
    429: "rate_limited",
    500: "internal_error",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}


def unauthorized_credentials() -> HTTPException:
    """Create a 401 response for missing or invalid authentication."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
