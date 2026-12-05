from typing import Annotated

from fastapi import Depends, HTTPException, Query

from core.pagination import (
    MAX_CURSOR_LENGTH,
    MAX_PAGE_SIZE,
    InvalidCursor,
    PageKey,
    decode_cursor,
)

PageLimit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]


def read_cursor(
    cursor: Annotated[
        str | None, Query(min_length=1, max_length=MAX_CURSOR_LENGTH)
    ] = None,
) -> PageKey | None:
    if cursor is None:
        return None
    try:
        return decode_cursor(cursor)
    except InvalidCursor as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


Cursor = Annotated[PageKey | None, Depends(read_cursor)]
