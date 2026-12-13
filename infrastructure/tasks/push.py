from celery import shared_task  # type: ignore[import-untyped]

from core.settings import get_settings
from infrastructure.tasks.base import ReliableTask, run_async
from infrastructure.tasks.database import task_sessions
from infrastructure.tasks.schedule import PROCESS_PUSH_OUTBOX
from notifications.outbox import process_batch
from notifications.provider import get_push_provider


async def drain_outbox() -> int:
    async with task_sessions() as sessions:
        return await process_batch(sessions, get_push_provider(get_settings()))


@shared_task(name=PROCESS_PUSH_OUTBOX, base=ReliableTask)  # type: ignore[untyped-decorator]
def process_push_outbox() -> int:
    return run_async(drain_outbox())
