"""`claudestra staff history list`: a staffer's history, oldest first. The sessions it had before, with when and
why each was rotated, come from its staff file, which every machine sees; its hires, dismissals, renames and
descriptions under any of its sessions come from claudestra's log, which each machine keeps for itself, so
those are what happened on this machine. Anyone's."""

from __future__ import annotations

from ..ops.common import read_log, verb_of
from ..session import Staffer
from .base import ReadOnlyAction

# The actions that make a staffer's history, by their verbs; a line that names its action more shortly counts as
# its verb's (ops/common.py).
EVENTS = (
    "session spawn",
    "staff hire",
    "staff dismiss",
    "session rename",
    "staff describe",
    "fix-name",
    "staff history add",
)


class StaffHistoryList(ReadOnlyAction):
    verb = "staff history list"

    def run(self) -> list[dict]:
        sf = Staffer.find(self.object).staff_file
        sessions = {sf.session, *sf.past_sessions}
        rows = [{"at": h.rotated, "event": "rotated", "session": h.session, "detail": h.reason} for h in sf.history]
        rows += [
            {"at": e.at or None, "event": e.action, "session": e.subject, "detail": e.detail or None}
            for e in read_log()
            if e.subject in sessions and verb_of(e) in EVENTS
        ]
        return sorted(rows, key=lambda r: r["at"] or "")
