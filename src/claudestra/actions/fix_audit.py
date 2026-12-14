"""`claudestra audit --fix`: fix the trivial drift the audit finds, as a development tool's --fix does.

An audit error that claudestra can fix safely says how (`AuditError.fix()`, audit_errors.py): today, an
staffer's staff file name following its session's title (NameMismatch). A folder change is only reported, never
followed, since following one could widen a manager's reach. Each fix is authorized on its own; the ones
the caller may take run together as a transaction, and the rest are reported as skipped, with the reason.
"""

from __future__ import annotations

from typing import Any

from ..errors import Refused
from ..ops.common import Logged
from ..plan import Did, Plan, note
from .base import Action, Transaction
from .permissions import Anyone


class FixAudit(Action):
    verb = "fix the audit"
    who = Anyone("each fix is authorized as its own verb")
    needs: list[str] = []

    def __init__(self, reports: list[str] | None = None):
        super().__init__()
        self.reports = reports
        self.fixes: list[Action] = []
        self.skipped: list[str] = []
        self.results: list[Any] = []  # what each fix did, once they have run

    def check(self) -> None:
        from .audit import Audit

        self.fixes, self.skipped = [], []
        for errors in Audit(self.reports).perform().values():
            for error in errors:
                if (fix := error.fix()) is None:
                    continue
                try:
                    fix.check()
                    fix.authorize()
                except Refused as e:
                    self.skipped.append(f"skip {error.subject}: {e}")
                    continue
                self.fixes.append(fix)

    def plan(self) -> Plan:
        """The facts are the plan of its fixes, taken together as one transaction; none where nothing is fixed."""
        fixes = Transaction(self.fixes).plan() if self.fixes else None
        return Plan((*(fixes.items if fixes else ()), *(note(line) for line in self.skipped)), fixes)

    def apply(self, plan: Plan) -> Did:
        if plan.facts is None:
            return Did()
        self.results = Transaction(self.fixes).apply(plan.facts)
        return Did.of(plan.facts.lines)

    def logged(self, plan: Plan, result: Did) -> list[Logged]:
        """Each fix's own entry, under its own verb."""
        return Transaction(self.fixes).logged(plan.facts, self.results) if plan.facts else []
