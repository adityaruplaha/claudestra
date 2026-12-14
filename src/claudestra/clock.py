"""The clock a wait runs on. Everything that polls for a condition does it through `Clock.wait_until`, on the
clock the context holds, so one place decides how time passes."""

from __future__ import annotations

import time
from collections.abc import Callable


class Clock:
    """The machine's own clock."""

    def now(self) -> float:
        """Seconds on a clock that only goes forward."""
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def wait_until[T](self, condition: Callable[[], T], seconds: float, poll: float = 0.25) -> T | None:
        """What `condition` gives once that is true, asked now and then every `poll` seconds; None once `seconds`
        have passed without it."""
        deadline = self.now() + seconds
        while True:
            if found := condition():
                return found
            if self.now() >= deadline:
                return None
            self.sleep(poll)
