from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class User:
    id: int
    email: str
    display_name: str | None
    timezone: str
    created_at: datetime
    role: str = "user"
    profile_cache_version: UUID | None = None
    mood_cache_version: UUID | None = None
    locale: str = "en"
