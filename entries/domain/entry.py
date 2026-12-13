from dataclasses import dataclass, field
from datetime import datetime

from core.pagination import PageKey

MAX_ENTRY_LENGTH = 10_000
MAX_SEARCH_LENGTH = 200
MAX_IDEMPOTENCY_KEY_LENGTH = 128


@dataclass(frozen=True)
class Entry:
    id: int
    user_id: int
    question_id: int
    text: str = field(repr=False)
    created_at: datetime
    updated_at: datetime

    @property
    def page_key(self) -> PageKey:
        return PageKey(self.created_at, self.id)


@dataclass(frozen=True)
class StoredEntryRequest:
    request_hash: str
    entry: Entry | None


class EntryNotFound(Exception):
    pass


class EntryRequestConflict(Exception):
    pass


class EntryQuestionChanged(Exception):
    pass


class EntryVersionConflict(Exception):
    pass
