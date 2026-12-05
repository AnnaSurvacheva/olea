from collections.abc import Awaitable, Callable
from datetime import datetime
from hashlib import sha256

from core.pagination import PageKey
from entries.domain.entry import Entry, EntryNotFound, EntryRequestConflict
from entries.domain.repositories import EntryRepository, EntryRequestRepository
from observability.metrics import ENTRIES_CREATED
from questions.use_cases.get_question_of_day import GetQuestionOfDay


class CreateEntry:
    """Associate a new entry with today's question and handle safe retries."""

    def __init__(
        self,
        entries: EntryRepository,
        requests: EntryRequestRepository,
        today: GetQuestionOfDay,
        commit: Callable[[], Awaitable[None]],
    ) -> None:
        self.entries = entries
        self.requests = requests
        self.today = today
        self.commit = commit

    async def execute(
        self,
        user_id: int,
        timezone: str,
        text: str,
        now: datetime,
        key: str | None,
    ) -> Entry:
        if key is not None:
            # Text is the entire validated create payload.
            request_hash = sha256(text.encode()).hexdigest()
            saved = await self.requests.claim(user_id, key, request_hash)
            if saved is not None:
                if saved.request_hash != request_hash:
                    raise EntryRequestConflict
                await self.commit()
                return saved.entry

        question = await self.today.execute(timezone, now=now)
        entry = await self.entries.create(user_id, question.id, text, now)
        if key is not None:
            await self.requests.save_response(user_id, key, entry)
        await self.commit()
        ENTRIES_CREATED.inc()
        return entry


class ManageEntries:
    def __init__(self, entries: EntryRepository) -> None:
        self.entries = entries

    async def get(self, user_id: int, entry_id: int) -> Entry:
        entry = await self.entries.get(user_id, entry_id)
        if entry is None:
            raise EntryNotFound
        return entry

    async def update(
        self, user_id: int, entry_id: int, text: str, now: datetime
    ) -> Entry:
        entry = await self.entries.update(user_id, entry_id, text, now)
        if entry is None:
            raise EntryNotFound
        return entry

    async def delete(self, user_id: int, entry_id: int) -> None:
        if not await self.entries.delete(user_id, entry_id):
            raise EntryNotFound

    async def list(
        self, user_id: int, limit: int, before: PageKey | None, search: str | None
    ) -> tuple[list[Entry], PageKey | None]:
        results = await self.entries.list(user_id, limit + 1, before, search)
        items = results[:limit]
        return items, items[-1].page_key if len(results) > limit else None
