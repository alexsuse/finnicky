from collections import defaultdict, deque
from collections.abc import Callable
from time import monotonic


class LoginRateLimiter:
    """In-memory sliding-window rate limiter keyed by client IP."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._attempts: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> deque[float]:
        bucket = self._attempts[key]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket

    def is_limited(self, key: str) -> bool:
        now = self._clock()
        bucket = self._prune(key, now)
        return len(bucket) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        now = self._clock()
        bucket = self._prune(key, now)
        bucket.append(now)

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)
