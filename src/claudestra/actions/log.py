"""`claudestra log`: claudestra's own record of what it did, newest last: who did what to which session, and
when. `Action.perform` writes a line to it for every changing action that ran; this reads them back."""

from __future__ import annotations

from ..ops.common import LogEntry, read_log
from .base import ReadOnlyAction


class Log(ReadOnlyAction):
    verb = "log"

    def __init__(self, session_id: str | None = None, last: int = 50):
        super().__init__(session_id)
        self.last = last

    def run(self) -> list[LogEntry]:
        entries = [e for e in read_log() if self.object is None or e.subject == self.object]
        return entries[-self.last :]
