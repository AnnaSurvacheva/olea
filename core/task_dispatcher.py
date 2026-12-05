from typing import Protocol

from pydantic import JsonValue

PING_TASK = "system.ping"


class TaskDispatchUnavailable(Exception):
    """The dispatcher could not confirm publication to the broker."""


class TaskDispatcher(Protocol):
    async def dispatch(self, task_name: str, /, **payload: JsonValue) -> str: ...
