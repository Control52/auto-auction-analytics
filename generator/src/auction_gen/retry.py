"""Bounded retries with jitter and interruptible, injectable waiting."""

import logging
import random
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)


class RetryError(Exception):
    """All attempts failed."""


class RetryPolicy:
    def __init__(
        self,
        max_attempts: int,
        base_delay: float,
        max_delay: float,
        backoff_factor: float = 2,
        jitter: float = 0.1,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._max_attempts = max_attempts
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._backoff_factor = backoff_factor
        self._jitter = jitter
        self._sleep = sleep

    def execute[T](self, fn: Callable[[], T]) -> T:
        for attempt in range(1, self._max_attempts + 1):
            try:
                return fn()
            except Exception as exc:
                if attempt == self._max_attempts:
                    raise RetryError(f"failed after {attempt} attempts") from exc
                delay = self._delay(attempt)
                logger.warning("Attempt %s failed (%s); retry in %.2fs", attempt, exc, delay)
                self._sleep(delay)
        raise AssertionError("max_attempts must be positive")

    def _delay(self, attempt: int) -> float:
        base = self._base_delay * self._backoff_factor ** (attempt - 1)
        return min(self._max_delay, base * random.uniform(1 - self._jitter, 1 + self._jitter))
