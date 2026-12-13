from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol

type Platform = Literal["ios"]
type PushEnvironment = Literal["sandbox", "production"]


class DeviceAlreadyRegistered(Exception):
    """The push token already belongs to another account."""


class PushResult(StrEnum):
    DELIVERED = "delivered"
    INVALID_TOKEN = "invalid_token"
    TEMPORARY_ERROR = "temporary_error"


@dataclass(frozen=True)
class DeviceRegistration:
    id: int
    platform: Platform
    environment: PushEnvironment


@dataclass(frozen=True)
class PushTarget:
    token: str = field(repr=False)
    platform: Platform
    environment: PushEnvironment


@dataclass(frozen=True)
class PushMessage:
    event_id: int
    title: str
    body: str


class PushProvider(Protocol):
    async def send(self, target: PushTarget, message: PushMessage) -> PushResult: ...


class DeviceRepository(Protocol):
    async def upsert(self, user_id: int, target: PushTarget) -> DeviceRegistration: ...

    async def remove(self, user_id: int, token: str) -> None: ...
