from datetime import datetime
from typing import Protocol

from core.pagination import PageKey
from entries.domain.entry import Entry, StoredEntryRequest


class EntryRepository(Protocol):
    async def create(
        self, user_id: int, question_id: int, text: str, now: datetime
    ) -> Entry: ...

    async def get(self, user_id: int, entry_id: int) -> Entry | None: ...

    async def update(
        self, user_id: int, entry_id: int, text: str, now: datetime
    ) -> Entry | None: ...

    async def delete(self, user_id: int, entry_id: int) -> bool: ...

    async def list(
        self, user_id: int, limit: int, before: PageKey | None, search: str | None
    ) -> list[Entry]: ...


class EntryRequestRepository(Protocol):
    async def claim(
        self, user_id: int, key: str, request_hash: str
    ) -> StoredEntryRequest | None:
        """Reserve a new key or return its committed response."""

    async def save_response(self, user_id: int, key: str, entry: Entry) -> None: ...
