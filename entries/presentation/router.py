from datetime import date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.dates import utc_now
from core.http_exceptions import ERROR_CODE_HEADER
from core.http_pagination import Cursor, PageLimit
from core.pagination import encode_cursor
from entries.domain.entry import (
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MAX_SEARCH_LENGTH,
    EntryNotFound,
    EntryQuestionChanged,
    EntryRequestConflict,
    EntryVersionConflict,
)
from entries.infrastructure.repositories import (
    SqlAlchemyEntryRepository,
    SqlAlchemyEntryRequestRepository,
)
from entries.presentation.schemas import (
    CreateEntryRequest,
    EntryPage,
    EntryResponse,
    UpdateEntryRequest,
)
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


def local_bounds(start: date, end: date, zone: str) -> tuple[datetime, datetime]:
    if start <= date.min or end >= date.max or not 0 <= (end - start).days < 366:
        raise HTTPException(
            status_code=422, detail="Use an ordered date range of at most 366 days"
        )
    timezone = ZoneInfo(zone)
    return (
        datetime.combine(start, time.min, timezone),
        datetime.combine(end + timedelta(days=1), time.min, timezone),
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": "Question or entry not found"},
        409: {"description": "Scheduled question changed"},
    },
)
async def create_entry(
    body: CreateEntryRequest,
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
        session.commit,
    )
    try:
        entry = await use_case.execute(
            user.id, user.timezone, body.text, now, key, body.expected_question_id
        )
    except EntryQuestionChanged as exc:
        raise HTTPException(
            status_code=409,
            headers={ERROR_CODE_HEADER: "question_changed"},
            detail=(
                "Today’s question has changed. "
                "You can copy your draft before returning to Today."
            ),
        ) from exc
    except NoQuestionScheduled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EntryNotFound as exc:
        raise HTTPException(status_code=404, detail="Entry not found") from exc
    except EntryRequestConflict as exc:
        raise HTTPException(
            status_code=422,
            detail="Idempotency-Key was used with a different body",
            headers={ERROR_CODE_HEADER: "idempotency_conflict"},
        ) from exc
    return EntryResponse.model_validate(entry)


@router.get("")
async def list_entries(
    user: CurrentUser,
    session: Session,
    before: Cursor,
    limit: PageLimit = 20,
    q: Annotated[str | None, Query(min_length=1, max_length=MAX_SEARCH_LENGTH)] = None,
    start_date: date | None = None,
    end_date: date | None = None,
    question_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> EntryPage:
    if q is not None and (not q.strip() or "\x00" in q):
        raise HTTPException(status_code=422, detail="Invalid search text")
    start_at = stop_at = None
    if start_date is not None or end_date is not None:
        if start_date is None or end_date is None:
            raise HTTPException(status_code=422, detail="Provide both calendar dates")
        start_at, stop_at = local_bounds(start_date, end_date, user.timezone)
    entries, next_key = await ManageEntries(SqlAlchemyEntryRepository(session)).list(
        user.id,
        limit,
        before,
        q,
        start_at=start_at,
        stop_at=stop_at,
        question_id=question_id,
    )
    return EntryPage(
        items=[EntryResponse.model_validate(entry) for entry in entries],
        next_cursor=encode_cursor(next_key) if next_key is not None else None,
    )


@router.get("/calendar")
async def entry_calendar(
    start_date: date, end_date: date, user: CurrentUser, session: Session
) -> dict[date, int]:
    start_at, stop_at = local_bounds(start_date, end_date, user.timezone)
    return await SqlAlchemyEntryRepository(session).count_days(
        user.id, user.timezone, start_at, stop_at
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


@router.patch(
    "/{entry_id}",
    responses={
        404: {"description": "Entry not found"},
        409: {"description": "Entry version changed"},
    },
)
async def update_entry(
    entry_id: EntryId,
    body: UpdateEntryRequest,
    user: CurrentUser,
    session: Session,
    now: CurrentTime,
) -> EntryResponse:
    try:
        entry = await ManageEntries(SqlAlchemyEntryRepository(session)).update(
            user.id, entry_id, body.text, now, body.expected_updated_at
        )
    except EntryVersionConflict as exc:
        raise HTTPException(
            status_code=409,
            detail="This reflection changed since you opened it.",
            headers={ERROR_CODE_HEADER: "entry_version_conflict"},
        ) from exc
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
