"""`claudestra session show`: one session in full."""

from __future__ import annotations

from ..errors import Refused
from ..ops import claude_version, inspect
from .base import ReadOnlyAction


class Show(ReadOnlyAction):
    verb = "session show"

    def check(self) -> None:
        if not self.object.here:
            raise Refused(f"{self.object.id} has no transcript on this machine")

    def run(self) -> dict:
        """What `inspect.session_info` gives, and for a running session the Claude Code versions its runs report
        and whether any is older than the one a start would run."""
        c = self.context
        r = self.object.record
        info = inspect.session_info(c.fs, c.trust, c.model, r, c.machine.hostname, r.state)
        if r.runs:
            info["claude_versions"] = sorted({run.version for run in r.runs if run.version})
            info["outdated"] = claude_version.outdated(r.runs, claude_version.current())
        return info
