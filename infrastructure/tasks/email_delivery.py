import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Literal
from uuid import uuid4

from redis.exceptions import RedisError

from core.email import (
    EmailDelivery,
    EmailMessageContent,
    EmailSender,
    TemporaryEmailError,
)
from core.settings import Settings
from infrastructure.redis.client import create_redis_client
from infrastructure.smtp import SmtpEmailSender, StubEmailSender
from observability.metrics import EMAIL_DELIVERIES

type SendResult = EmailDelivery | Literal["skipped", "duplicate", "redis_unavailable"]

_RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


async def send_email(
    settings: Settings, recipient: str, content: EmailMessageContent
) -> EmailDelivery:
    sender: EmailSender = (
        SmtpEmailSender(settings)
        if settings.email_delivery == "smtp"
        else StubEmailSender()
    )
    try:
        result = await asyncio.to_thread(sender.send, recipient, content)
    except TemporaryEmailError:
        EMAIL_DELIVERIES.labels(result="temporary_error").inc()
        raise
    EMAIL_DELIVERIES.labels(result=result).inc()
    return result


async def claim_delivery(
    settings: Settings,
    key: str,
    ttl_seconds: int,
    send: Callable[[], Awaitable[SendResult]],
    *,
    release_after_send: bool = False,
) -> SendResult:
    owner = uuid4().hex
    async with create_redis_client(settings, security=True) as redis:
        try:
            if not await redis.set(key, owner, nx=True, ex=ttl_seconds):
                return "duplicate"
        except RedisError:
            return "redis_unavailable"
        release = release_after_send
        try:
            return await send()
        except TemporaryEmailError:
            release = True
            raise
        finally:
            if release:
                with suppress(RedisError):
                    await redis.eval(_RELEASE, 1, key, owner)
