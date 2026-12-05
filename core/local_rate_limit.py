from collections import OrderedDict
from math import ceil
from time import monotonic


class LocalRegistrationLimiter:
    """Bound registration attempts and memory in each API process during an outage."""

    def __init__(self, capacity: int = 4096) -> None:
        self._capacity = capacity
        self._windows: OrderedDict[str, tuple[int, float]] = OrderedDict()

    async def consume(self, key: str, limit: int, window: int) -> int:
        now = monotonic()
        while self._windows:
            oldest = next(iter(self._windows))
            if self._windows[oldest][1] > now:
                break
            del self._windows[oldest]
        count, expires = self._windows.get(key, (0, now + window))
        if count >= limit:
            return ceil(expires - now)
        if count == 0 and len(self._windows) >= self._capacity:
            return ceil(next(iter(self._windows.values()))[1] - now)
        self._windows[key] = count + 1, expires
        return 0
