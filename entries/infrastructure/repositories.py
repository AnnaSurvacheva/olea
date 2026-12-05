from datetime import datetime

from sqlalchemy import delete, func, literal_column, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.pagination import PageKey
from entries.domain.entry import Entry, StoredEntryRequest
from entries.infrastructure.models import (
    SEARCH_CONFIGURATION,
    EntryModel,
    EntryRequestModel,
)


def to_entry(row: EntryModel) -> Entry:
    return Entry(
        id=row.id,
        user_id=row.user_id,
        question_id=row.question_id,
        text=row.text,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyEntryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self, user_id: int, question_id: int, text: str, now: datetime
    ) -> Entry:
        row = EntryModel(
            user_id=user_id,
            question_id=question_id,
            text=text,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return to_entry(row)

    async def get(self, user_id: int, entry_id: int) -> Entry | None:
        row = await self.session.scalar(
            select(EntryModel).where(
                EntryModel.user_id == user_id, EntryModel.id == entry_id
            )
        )
        return to_entry(row) if row is not None else None

    async def update(
        self, user_id: int, entry_id: int, text: str, now: datetime
    ) -> Entry | None:
        row = await self.session.scalar(
            update(EntryModel)
            .where(EntryModel.user_id == user_id, EntryModel.id == entry_id)
            .values(text=text, updated_at=now)
            .returning(EntryModel)
        )
        return to_entry(row) if row is not None else None

    async def delete(self, user_id: int, entry_id: int) -> bool:
        deleted_id = await self.session.scalar(
            delete(EntryModel)
            .where(EntryModel.user_id == user_id, EntryModel.id == entry_id)
            .returning(EntryModel.id)
        )
        return deleted_id is not None

    async def list(
        self, user_id: int, limit: int, before: PageKey | None, search: str | None
    ) -> list[Entry]:
        query = select(
            EntryModel.id,
            EntryModel.question_id,
            EntryModel.text,
            EntryModel.created_at,
            EntryModel.updated_at,
        ).where(EntryModel.user_id == user_id)
        if before is not None:
            query = query.where(tuple_(EntryModel.created_at, EntryModel.id) < before)
        if search is not None:
            terms = func.websearch_to_tsquery(
                literal_column(SEARCH_CONFIGURATION), search
            )
            query = query.where(EntryModel.search_vector.bool_op("@@")(terms))
        rows = await self.session.execute(
            query.order_by(EntryModel.created_at.desc(), EntryModel.id.desc()).limit(
                limit
            )
        )
        return [
            Entry(
                id=row.id,
                user_id=user_id,
                question_id=row.question_id,
                text=row.text,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]


class SqlAlchemyEntryRequestRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def claim(
        self, user_id: int, key: str, request_hash: str
    ) -> StoredEntryRequest | None:
        # A concurrent retry waits for the first transaction. The reservation,
        # entry and response are committed together, including after a retry.
        reserved = await self.session.scalar(
            insert(EntryRequestModel)
            .values(user_id=user_id, key=key, request_hash=request_hash)
            .on_conflict_do_nothing(index_elements=["user_id", "key"])
            .returning(EntryRequestModel.key)
        )
        if reserved is not None:
            return None

        row = await self.session.get(EntryRequestModel, (user_id, key))
        if row is None or row.response is None:
            raise RuntimeError("Idempotency record is missing its committed response")
        data = row.response
        return StoredEntryRequest(
            request_hash=row.request_hash,
            entry=Entry(
                user_id=user_id,
                id=int(data["id"]),
                question_id=int(data["question_id"]),
                text=str(data["text"]),
                created_at=datetime.fromisoformat(str(data["created_at"])),
                updated_at=datetime.fromisoformat(str(data["updated_at"])),
            ),
        )

    async def save_response(self, user_id: int, key: str, entry: Entry) -> None:
        await self.session.execute(
            update(EntryRequestModel)
            .where(EntryRequestModel.user_id == user_id, EntryRequestModel.key == key)
            .values(
                response={
                    "id": entry.id,
                    "question_id": entry.question_id,
                    "text": entry.text,
                    "created_at": entry.created_at.isoformat(),
                    "updated_at": entry.updated_at.isoformat(),
                }
            )
        )
