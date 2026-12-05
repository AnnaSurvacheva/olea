from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal, Protocol
from uuid import UUID

EMAIL_TASK = "email.send"


@dataclass(frozen=True)
class UserRegistered:
    user_id: int


@dataclass(frozen=True)
class PasswordResetRequested:
    user_id: int
    request_id: UUID


@dataclass(frozen=True)
class ReminderDue:
    user_id: int
    local_date: date
    scheduled_for: datetime


type EmailEvent = UserRegistered | PasswordResetRequested | ReminderDue


class EmailEvents(Protocol):
    async def publish(self, event: EmailEvent) -> None: ...


@dataclass(frozen=True)
class EmailMessageContent:
    subject: str
    text: str = field(repr=False)
    html: str = field(repr=False)


type EmailDelivery = Literal["sent", "stub", "delivery_unknown", "rejected"]


class TemporaryEmailError(OSError):
    """The server could not have accepted the message and a retry may succeed."""


class EmailSender(Protocol):
    def send(self, recipient: str, content: EmailMessageContent) -> EmailDelivery: ...
