from time import perf_counter

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from observability.metrics import (
    HTTP_DURATION,
    HTTP_IN_PROGRESS,
    HTTP_REQUESTS,
    scrape_registry,
)

router = APIRouter(include_in_schema=False)
_EXCLUDED_PATHS = {"/metrics", "/healthcheck", "/readyz"}
_METHODS = {
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "HEAD",
    "OPTIONS",
    "TRACE",
    "CONNECT",
}


def route_template(scope: Scope) -> str:
    route = scope.get("route")
    endpoint = scope.get("endpoint")
    if route is None and endpoint is not None:
        # Starlette's plain routes, including the generated docs, expose the
        # endpoint without setting scope['route'].
        router = getattr(scope.get("app"), "router", None)
        route = next(
            (
                candidate
                for candidate in getattr(router, "routes", ())
                if getattr(candidate, "endpoint", None) is endpoint
            ),
            None,
        )
    return getattr(route, "path_format", None) or "unmatched"


@router.get("/metrics")
def metrics() -> Response:
    return Response(
        generate_latest(scrape_registry()),
        headers={"Content-Type": CONTENT_TYPE_LATEST, "Cache-Control": "no-store"},
    )


class HttpMetricsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"].removeprefix(scope.get("root_path", "")).rstrip("/")
        if path in _EXCLUDED_PATHS:
            await self.app(scope, receive, send)
            return

        started = perf_counter()
        method = scope["method"] if scope["method"] in _METHODS else "OTHER"
        status = 500
        recorded = False
        HTTP_IN_PROGRESS.inc()

        def observe() -> None:
            nonlocal recorded
            if recorded:
                return
            recorded = True
            labels = (method, route_template(scope), str(status))
            HTTP_REQUESTS.labels(*labels).inc()
            HTTP_DURATION.labels(*labels).observe(perf_counter() - started)
            HTTP_IN_PROGRESS.dec()

        async def measured_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if message["type"] == "http.response.body" and not message.get(
                "more_body", False
            ):
                observe()

        try:
            await self.app(scope, receive, measured_send)
        finally:
            observe()
