from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class PasswordResetToken:
    id: int
    user_id: int
    token_hash: str
    expires_at: datetime
    consumed_at: datetime | None


@dataclass(frozen=True)
class GeneratedPasswordResetToken:
    plain_token: str = field(repr=False)
    token_hash: str


@dataclass(frozen=True)
class PasswordResetDelivery:
    email: str
    plain_token: str = field(repr=False)
