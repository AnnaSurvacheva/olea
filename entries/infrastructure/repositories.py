from datetime import date, datetime

from sqlalchemy import (
    Date,
    and_,
    cast,
    delete,
    func,
    literal_column,
    select,
    tuple_,
    update,
)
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
        self,
        user_id: int,
        entry_id: int,
        text: str,
        now: datetime,
        *,
        expected_updated_at: datetime | None = None,
    ) -> Entry | None:
        query = update(EntryModel).where(
            EntryModel.user_id == user_id, EntryModel.id == entry_id
        )
        if expected_updated_at is not None:
            query = query.where(EntryModel.updated_at == expected_updated_at)
        row = await self.session.scalar(
            query.values(
                text=text,
                updated_at=func.greatest(
                    now,
                    EntryModel.updated_at + literal_column("INTERVAL '1 microsecond'"),
                ),
            ).returning(EntryModel)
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
        self,
        user_id: int,
        limit: int,
        before: PageKey | None,
        search: str | None,
        *,
        start_at: datetime | None = None,
        stop_at: datetime | None = None,
        question_id: int | None = None,
    ) -> list[Entry]:
        query = select(
            EntryModel.id,
            EntryModel.question_id,
            EntryModel.text,
            EntryModel.created_at,
            EntryModel.updated_at,
        ).where(EntryModel.user_id == user_id)
        if start_at is not None:
            query = query.where(EntryModel.created_at >= start_at)
        if stop_at is not None:
            query = query.where(EntryModel.created_at < stop_at)
        if question_id is not None:
            query = query.where(EntryModel.question_id == question_id)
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

    async def count_days(
        self, user_id: int, timezone: str, start_at: datetime, stop_at: datetime
    ) -> dict[date, int]:
        day = cast(func.timezone(timezone, EntryModel.created_at), Date)
        rows = await self.session.execute(
            select(day, func.count())
            .where(
                EntryModel.user_id == user_id,
                EntryModel.created_at >= start_at,
                EntryModel.created_at < stop_at,
            )
            .group_by(day)
        )
        return {date_key: count for date_key, count in rows}


class SqlAlchemyEntryRequestRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def claim(
        self, user_id: int, key: str, request_hash: str
    ) -> StoredEntryRequest | None:
        # A concurrent retry waits for the first transaction. The reservation,
        # entry and reference are committed together, including after a retry.
        reserved = await self.session.scalar(
            insert(EntryRequestModel)
            .values(user_id=user_id, key=key, request_hash=request_hash)
            .on_conflict_do_nothing(index_elements=["user_id", "key"])
            .returning(EntryRequestModel.key)
        )
        if reserved is not None:
            return None

        stored_hash, entry = (
            await self.session.execute(
                select(EntryRequestModel.request_hash, EntryModel)
                .outerjoin(
                    EntryModel,
                    and_(
                        EntryModel.id == EntryRequestModel.entry_id,
                        EntryModel.user_id == EntryRequestModel.user_id,
                    ),
                )
                .where(
                    EntryRequestModel.user_id == user_id,
                    EntryRequestModel.key == key,
                )
            )
        ).one()
        return StoredEntryRequest(stored_hash, to_entry(entry) if entry else None)

    async def attach_entry(self, user_id: int, key: str, entry_id: int) -> None:
        await self.session.execute(
            update(EntryRequestModel)
            .where(EntryRequestModel.user_id == user_id, EntryRequestModel.key == key)
            .values(entry_id=entry_id)
        )
