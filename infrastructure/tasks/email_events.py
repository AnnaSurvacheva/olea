import logging

from pydantic import JsonValue

from core.email import (
    EMAIL_TASK,
    EmailEvent,
    PasswordResetRequested,
    ReminderDue,
    UserRegistered,
)
from core.task_dispatcher import TaskDispatcher, TaskDispatchUnavailable

logger = logging.getLogger(__name__)


def email_task_payload(event: EmailEvent) -> dict[str, JsonValue]:
    match event:
        case UserRegistered(user_id):
            return {"kind": "welcome", "user_id": user_id}
        case PasswordResetRequested(user_id, request_id):
            return {
                "kind": "password_reset",
                "user_id": user_id,
                "request_id": str(request_id),
            }
        case ReminderDue(user_id, day, timestamp):
            return {
                "kind": "reminder",
                "user_id": user_id,
                "local_date": day.isoformat(),
                "scheduled_for": timestamp.isoformat(),
            }


class TaskEmailEvents:
    def __init__(self, dispatcher: TaskDispatcher) -> None:
        self.dispatcher = dispatcher

    async def publish(self, event: EmailEvent) -> None:
        try:
            await self.dispatcher.dispatch(EMAIL_TASK, **email_task_payload(event))
        except TaskDispatchUnavailable:
            logger.warning(
                "Email event publication failed event=%s", type(event).__name__
            )
