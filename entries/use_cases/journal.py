from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime
from hashlib import sha256

from core.pagination import PageKey
from entries.domain.entry import (
    Entry,
    EntryNotFound,
    EntryQuestionChanged,
    EntryRequestConflict,
    EntryVersionConflict,
)
from entries.domain.repositories import EntryRepository, EntryRequestRepository
from observability.metrics import ENTRIES_CREATED
from questions.use_cases.get_question_of_day import (
    GetQuestionOfDay,
    NoQuestionScheduled,
)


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
        expected_question_id: int | None = None,
    ) -> Entry:
        if key is not None:
            payload = (
                text
                if expected_question_id is None
                else f"{expected_question_id}\0{text}"
            )
            request_hash = sha256(payload.encode()).hexdigest()
            saved = await self.requests.claim(user_id, key, request_hash)
            if saved is not None:
                if saved.request_hash != request_hash:
                    raise EntryRequestConflict
                if saved.entry is None:
                    raise EntryNotFound
                await self.commit()
                # The verified retry supplies its own original text. Nothing in
                # storage preserves an earlier version of the reflection.
                return replace(
                    saved.entry, text=text, updated_at=saved.entry.created_at
                )

        try:
            question = await self.today.execute(timezone, now=now)
        except NoQuestionScheduled as exc:
            if expected_question_id is not None:
                raise EntryQuestionChanged from exc
            raise
        if expected_question_id is not None and question.id != expected_question_id:
            raise EntryQuestionChanged
        entry = await self.entries.create(user_id, question.id, text, now)
        if key is not None:
            await self.requests.attach_entry(user_id, key, entry.id)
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
        self,
        user_id: int,
        entry_id: int,
        text: str,
        now: datetime,
        expected_updated_at: datetime | None = None,
    ) -> Entry:
        entry = await self.entries.update(
            user_id, entry_id, text, now, expected_updated_at=expected_updated_at
        )
        if entry is None:
            if expected_updated_at is not None and await self.entries.get(
                user_id, entry_id
            ):
                raise EntryVersionConflict
            raise EntryNotFound
        return entry

    async def delete(self, user_id: int, entry_id: int) -> None:
        if not await self.entries.delete(user_id, entry_id):
            raise EntryNotFound

    async def list(
        self,
        user_id: int,
        limit: int,
        before: PageKey | None,
        search: str | None,
        *,
        start_at: datetime | None = None,
        stop_at: datetime | None = None,
        question_id: int | None = None,
    ) -> tuple[list[Entry], PageKey | None]:
        results = await self.entries.list(
            user_id,
            limit + 1,
            before,
            search,
            start_at=start_at,
            stop_at=stop_at,
            question_id=question_id,
        )
        items = results[:limit]
        return items, items[-1].page_key if len(results) > limit else None
