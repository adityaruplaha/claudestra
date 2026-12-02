"""`claudestra config check`: trust.yaml and staff.d/ against this machine."""

from __future__ import annotations

from ..ops import inspect
from .base import ReadOnlyAction
from .permissions import permission_problems


class ConfigCheck(ReadOnlyAction):
    verb = "config check"

    def run(self) -> tuple[list[str], list[str]]:
        """(problems, warnings)."""
        c = self.context
        problems, warnings = inspect.config_report(c.fs, c.trust, c.machine.hostname)
        return problems + permission_problems(c.trust.permissions), warnings
