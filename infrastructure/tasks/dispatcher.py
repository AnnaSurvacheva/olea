import asyncio

from celery import Celery  # type: ignore[import-untyped]
from kombu.exceptions import KombuError  # type: ignore[import-untyped]
from pydantic import JsonValue
from redis.exceptions import RedisError

from core.logging_config import request_id
from core.task_dispatcher import TaskDispatchUnavailable
from infrastructure.tasks.celery_app import PUBLISH_TIMEOUT


class CeleryTaskDispatcher:
    def __init__(self, app: Celery) -> None:
        self._app = app

    def _publish(self, task_name: str, payload: dict[str, JsonValue]) -> str:
        signature = self._app.signature(task_name, kwargs=payload)
        correlation_id = request_id.get()
        if correlation_id is not None:
            signature.set(headers={"request_id": correlation_id})
        result = signature.apply_async(retry=False)
        return str(result.id)

    async def dispatch(self, task_name: str, /, **payload: JsonValue) -> str:
        try:
            async with asyncio.timeout(PUBLISH_TIMEOUT):
                return await asyncio.to_thread(self._publish, task_name, payload)
        except (KombuError, RedisError, OSError):
            raise TaskDispatchUnavailable from None
