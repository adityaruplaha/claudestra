"""`claudestra audit --fix`: fix the trivial drift the audit finds, as a development tool's --fix does.

An audit error that claudestra can fix safely says how (`AuditError.fix()`, audit_errors.py): today, an
staffer's staff file name following its session's title (NameMismatch). A folder change is only reported, never
followed, since following one could widen a manager's reach. Each fix is authorized on its own; the ones
the caller may take run together, all or nothing, and the rest are reported as skipped, with the reason.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..errors import Refused
from ..ops.common import Logged, Undo
from ..plan import Did, Plan, note
from .base import Action
from .permissions import Anyone
from .steps import Part, Steps


class FixAudit(Action):
    verb = "fix the audit"
    who = Anyone("each fix is authorized as its own verb")
    needs: list[str] = []

    def __init__(self, reports: list[str] | None = None):
        super().__init__()
        self.reports = reports
        self.fixes: list[Action] = []  # each of them reversible, so that a later one's failure puts it back
        self.skipped: list[str] = []
        self.results: list[Any] = []  # what each fix did, once they have run

    def check(self) -> None:
        from .audit import Audit

        self.fixes, self.skipped = [], []
        for errors in Audit(self.reports).perform().values():
            for error in errors:
                if (fix := error.fix()) is None:
                    continue
                if not fix.reversible:
                    raise TypeError(f"{fix.verb} cannot be undone, so it is no fix of an audit")
                try:
                    fix.check()
                    fix.authorize()
                except Refused as e:
                    self.skipped.append(f"skip {error.subject}: {e}")
                    continue
                self.fixes.append(fix)

    def plan(self) -> Plan:
        """The facts are the plan of each fix, in order."""
        plans = tuple(fix.plan() for fix in self.fixes)
        return Plan((*(item for p in plans for item in p.items), *(note(line) for line in self.skipped)), plans)

    def apply(self, plan: Plan) -> Did:
        with Undo() as undo:  # all or nothing: a fix that fails takes back those before it
            self.results = Steps([Part(fix) for fix in self.fixes]).run(undo)
        return Did.of(line for its in plan.facts for line in its.lines)

    def logged(self, plan: Plan, result: Did) -> list[Logged]:
        """Each fix's own entry, under its own verb."""
        entries = []
        for fix, its, got in zip(self.fixes, plan.facts, self.results, strict=True):
            said = fix.logged(its, got)
            entries += [replace(e, verb=e.verb or fix.verb) for e in (said if isinstance(said, list) else [said])]
        return entries
