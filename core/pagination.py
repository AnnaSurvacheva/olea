"""Keyset pagination shared by the journal collections."""

import base64
import json
from datetime import UTC, datetime
from typing import NamedTuple

MAX_PAGE_SIZE = 100
MAX_CURSOR_LENGTH = 128


class PageKey(NamedTuple):
    created_at: datetime
    id: int


class InvalidCursor(ValueError):
    pass


def encode_cursor(key: PageKey) -> str:
    data = json.dumps(
        [key.created_at.astimezone(UTC).isoformat(), key.id], separators=(",", ":")
    )
    return base64.urlsafe_b64encode(data.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> PageKey:
    try:
        if not 1 <= len(cursor) <= MAX_CURSOR_LENGTH:
            raise ValueError
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        if (
            not isinstance(data, list)
            or len(data) != 2
            or not isinstance(data[0], str)
            or type(data[1]) is not int
            or not 1 <= data[1] <= 2**31 - 1
        ):
            raise ValueError
        created_at = datetime.fromisoformat(data[0])
        if created_at.tzinfo is None:
            raise ValueError
        key = PageKey(created_at.astimezone(UTC), data[1])
        # Reject alternate encodings and timestamps that this API never emits.
        if encode_cursor(key) != cursor:
            raise ValueError
        return key
    except (ValueError, OverflowError, RecursionError) as exc:
        raise InvalidCursor("Invalid pagination cursor") from exc
