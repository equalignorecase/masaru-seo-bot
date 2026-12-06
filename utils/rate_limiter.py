"""Async rate limiter, retry with exponential backoff + jitter, and circuit breaker."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable


class AsyncRateLimiter:
    """Simple token-interval async rate limiter safe for single-process asyncio."""

    def __init__(self, min_interval_seconds: float) -> None:
        self._min_interval = max(0.0, min_interval_seconds)
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_call
            if elapsed < self._min_interval:
                await asyncio.sleep(self._min_interval - elapsed)
            self._last_call = time.monotonic()


class CircuitBreakerOpenError(RuntimeError):
    """Raised when a circuit breaker is open due to repeated upstream failures."""


class CircuitBreaker:
    """Lightweight async circuit breaker to avoid hammering failing APIs."""

    def __init__(self, failure_threshold: int = 5, recovery_seconds: float = 300.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._failure_count = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if time.monotonic() - self._opened_at >= self.recovery_seconds:
            # Half-open: allow next attempt
            self._opened_at = None
            self._failure_count = 0
            return False
        return True

    def record_success(self) -> None:
        self._failure_count = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failure_count += 1
        if self._failure_count >= self.failure_threshold:
            self._opened_at = time.monotonic()


async def retry_with_backoff[T](
    fn: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable_exceptions: tuple[type[Exception], ...] = (Exception,),
    get_retry_after: Callable[[Exception], float | None] | None = None,
) -> T:
    """Execute an async callable with exponential backoff and full jitter."""
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return await fn()
        except retryable_exceptions as exc:
            last_exc = exc
            if attempt >= max_attempts:
                break
            retry_after = get_retry_after(exc) if get_retry_after else None
            if retry_after is not None and retry_after > 0:
                delay = min(retry_after, max_delay)
            else:
                exp_delay = min(max_delay, base_delay * (2 ** (attempt - 1)))
                delay = random.uniform(exp_delay * 0.5, exp_delay)
            await asyncio.sleep(delay)
    assert last_exc is not None
    raise last_exc
