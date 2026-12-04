from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.dates import utc_now
from core.http_pagination import Cursor, PageLimit
from core.pagination import encode_cursor
from entries.domain.entry import (
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MAX_SEARCH_LENGTH,
    EntryNotFound,
    EntryRequestConflict,
)
from entries.infrastructure.repositories import (
    SqlAlchemyEntryRepository,
    SqlAlchemyEntryRequestRepository,
)
from entries.presentation.schemas import EntryPage, EntryResponse, WriteEntry
from entries.use_cases.journal import CreateEntry, ManageEntries
from questions.infrastructure.repositories.question_repository import (
    SqlAlchemyQuestionRepository,
)
from questions.use_cases.get_question_of_day import (
    GetQuestionOfDay,
    NoQuestionScheduled,
)
from users.domain.entities.user import User
from users.presentation.dependencies import get_current_user

router = APIRouter(prefix="/entries", tags=["Entries"])

Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentTime = Annotated[datetime, Depends(utc_now)]
EntryId = Annotated[int, Path(ge=1, le=2**31 - 1)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={404: {"description": "No question is scheduled for the local day"}},
)
async def create_entry(
    body: WriteEntry,
    user: CurrentUser,
    session: Session,
    now: CurrentTime,
    key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=MAX_IDEMPOTENCY_KEY_LENGTH,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
        ),
    ] = None,
) -> EntryResponse:
    use_case = CreateEntry(
        SqlAlchemyEntryRepository(session),
        SqlAlchemyEntryRequestRepository(session),
        GetQuestionOfDay(SqlAlchemyQuestionRepository(session)),
    )
    try:
        entry = await use_case.execute(user.id, user.timezone, body.text, now, key)
    except NoQuestionScheduled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EntryRequestConflict as exc:
        raise HTTPException(
            status_code=422, detail="Idempotency-Key was used with a different body"
        ) from exc
    result = EntryResponse.model_validate(entry)
    await session.commit()
    return result


@router.get("")
async def list_entries(
    user: CurrentUser,
    session: Session,
    before: Cursor,
    limit: PageLimit = 20,
    q: Annotated[str | None, Query(min_length=1, max_length=MAX_SEARCH_LENGTH)] = None,
) -> EntryPage:
    if q is not None and (not q.strip() or "\x00" in q):
        raise HTTPException(status_code=422, detail="Invalid search text")
    entries, next_key = await ManageEntries(SqlAlchemyEntryRepository(session)).list(
        user.id, limit, before, q
    )
    return EntryPage(
        items=[EntryResponse.model_validate(entry) for entry in entries],
        next_cursor=encode_cursor(next_key) if next_key is not None else None,
    )


@router.get("/{entry_id}", responses={404: {"description": "Entry not found"}})
async def get_entry(
    entry_id: EntryId, user: CurrentUser, session: Session
) -> EntryResponse:
    try:
        entry = await ManageEntries(SqlAlchemyEntryRepository(session)).get(
            user.id, entry_id
        )
    except EntryNotFound as exc:
        raise HTTPException(status_code=404, detail="Entry not found") from exc
    return EntryResponse.model_validate(entry)


@router.patch("/{entry_id}", responses={404: {"description": "Entry not found"}})
async def update_entry(
    entry_id: EntryId,
    body: WriteEntry,
    user: CurrentUser,
    session: Session,
    now: CurrentTime,
) -> EntryResponse:
    try:
        entry = await ManageEntries(SqlAlchemyEntryRepository(session)).update(
            user.id, entry_id, body.text, now
        )
    except EntryNotFound as exc:
        raise HTTPException(status_code=404, detail="Entry not found") from exc
    result = EntryResponse.model_validate(entry)
    await session.commit()
    return result


@router.delete(
    "/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Entry not found"}},
)
async def delete_entry(entry_id: EntryId, user: CurrentUser, session: Session) -> None:
    try:
        await ManageEntries(SqlAlchemyEntryRepository(session)).delete(
            user.id, entry_id
        )
    except EntryNotFound as exc:
        raise HTTPException(status_code=404, detail="Entry not found") from exc
    await session.commit()
