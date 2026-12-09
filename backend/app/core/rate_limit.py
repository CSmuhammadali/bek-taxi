import time
from collections import defaultdict, deque

from app.core.errors import RateLimitedError


class RateLimiter:
    """Sliding-window limiter kept in process memory.

    Good enough for a single API instance; move the counters to Redis when running several.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str, limit: int, window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            raise RateLimitedError(details={"retry_after_seconds": int(window_seconds - (now - hits[0])) + 1})
        hits.append(now)
        if len(self._hits) > 50_000:
            self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v})
