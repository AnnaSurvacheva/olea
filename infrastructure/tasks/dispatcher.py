import asyncio

from celery import Celery  # type: ignore[import-untyped]
from kombu.exceptions import KombuError  # type: ignore[import-untyped]
from pydantic import JsonValue
from redis.exceptions import RedisError

from core.task_dispatcher import TaskDispatchUnavailable
from infrastructure.tasks.celery_app import PUBLISH_TIMEOUT


class CeleryTaskDispatcher:
    def __init__(self, app: Celery) -> None:
        self._app = app

    def _publish(self, task_name: str, payload: dict[str, JsonValue]) -> str:
        result = self._app.signature(task_name, kwargs=payload).apply_async(retry=False)
        return str(result.id)

    async def dispatch(self, task_name: str, /, **payload: JsonValue) -> str:
        try:
            async with asyncio.timeout(PUBLISH_TIMEOUT):
                return await asyncio.to_thread(self._publish, task_name, payload)
        except (KombuError, RedisError, OSError):
            raise TaskDispatchUnavailable from None
