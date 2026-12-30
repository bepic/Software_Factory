"""Measures how long the computer is awake, and notices when it was asleep."""

import math
import threading
import time
from collections.abc import Callable
from typing import Self

SECONDS_BETWEEN_CHECKS = 0.5
# A busy computer is a little late. The rest of a longer gap was sleep.
MOST_SECONDS_PER_CHECK = 1
SECONDS_THAT_COUNT_AS_SLEEP = 30


class AwakeClock:
    """Checks the time regularly while it is open. A late check shows a sleep."""

    def __init__(
        self,
        limit_seconds: float = math.inf,
        at_limit: Callable[[], None] = lambda: None,
    ) -> None:
        self._limit_seconds = limit_seconds
        self._at_limit = at_limit
        self._seconds_awake = 0.0
        self._has_slept = False
        self._last_check = _read_clocks()
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._keep_checking, daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._closed.set()
        self._thread.join()

    def has_slept(self) -> bool:
        # Right after a sleep, the regular check may not have come yet.
        self._check()
        return self._has_slept

    def _keep_checking(self) -> None:
        while not self._closed.wait(SECONDS_BETWEEN_CHECKS):
            self._check()
            if self._seconds_awake >= self._limit_seconds:
                self._at_limit()
                return

    def _check(self) -> None:
        with self._lock:
            now = _read_clocks()
            passed = max(
                after - before
                for before, after in zip(self._last_check, now, strict=True)
            )
            self._last_check = now
            self._seconds_awake += min(passed, MOST_SECONDS_PER_CHECK)
            if passed >= SECONDS_THAT_COUNT_AS_SLEEP:
                self._has_slept = True


def _read_clocks() -> tuple[float, float]:
    # Depending on the system, the first one stands still during a sleep.
    return time.monotonic(), time.time()
