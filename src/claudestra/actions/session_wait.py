"""A wait: a reading action that holds until a condition is true, or refuses when it times out.
Workflows use it between steps (Compact waits for a session to come up idle)."""

from __future__ import annotations

from collections.abc import Callable

from ..errors import Refused
from ..plan import Plan
from .base import ReadOnlyAction

POLL = 0.5


class Wait(ReadOnlyAction):
    verb = "session wait"

    def __init__(self, what: str, condition: Callable[[], bool], seconds: float):
        super().__init__()
        self.what, self.condition, self.seconds = what, condition, seconds

    def plan(self) -> Plan:
        return Plan.of([f"wait up to {self.seconds:g}s for {self.what}"])

    def run(self) -> None:
        if not self.context.clock.wait_until(self.condition, self.seconds, POLL):
            raise Refused(f"gave up waiting {self.seconds:g}s for {self.what}")
