"""Application port for a shared fixed-window request budget."""

from typing import Protocol


class RateLimitUnavailable(Exception):
    pass


class RateLimiter(Protocol):
    async def consume(self, key: str, limit: int, window: int) -> int:
        """Use one attempt. Return seconds to retry when denied, otherwise zero."""
