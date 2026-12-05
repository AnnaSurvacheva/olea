import inspect
import json

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.responses import Response

from auth.presentation.error_handler import register_auth_error


@pytest.mark.asyncio
async def test_non_auth_validation_keeps_fastapi_response_format() -> None:
    app = FastAPI()
    register_auth_error(app)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/questions",
            "headers": [],
        }
    )
    error = RequestValidationError(
        [{"type": "missing", "loc": ("body", "title"), "msg": "Field required"}]
    )
    handler = app.exception_handlers[RequestValidationError]
    result = handler(request, error)
    response = await result if inspect.isawaitable(result) else result

    assert isinstance(response, Response)
    assert response.status_code == 422
    assert isinstance(json.loads(bytes(response.body))["detail"], list)
