"""`claudestra staff autostart` with no value given: whether a machine's login unit starts a staffer (anyone)."""

from __future__ import annotations

from .base import ReadOnlyAction


class ShowStaffAutostart(ReadOnlyAction):
    verb = "staff autostart show"

    def __init__(self, session_id: str, host: str | None = None):
        super().__init__(session_id)
        self.host = host

    def run(self) -> bool:
        c = self.context
        return self.object in c.trust.autostart(self.host or c.machine.hostname)
