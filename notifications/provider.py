import logging

from core.settings import Settings
from notifications.domain import PushMessage, PushProvider, PushResult, PushTarget

logger = logging.getLogger(__name__)


class LoggingPushProvider:
    def __init__(self, result: PushResult = PushResult.DELIVERED) -> None:
        self.result = result

    async def send(self, target: PushTarget, message: PushMessage) -> PushResult:
        logger.info(
            "push simulated event_id=%s result=%s", message.event_id, self.result
        )
        return self.result


def get_push_provider(settings: Settings) -> PushProvider:
    factories = {"logging": LoggingPushProvider}
    return factories[settings.push_provider](settings.push_logging_result)
