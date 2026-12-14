"""Bring a staffer's staff file name into step with its session's title, as after a /rename typed inside the
session. Only the staff file's name line changes. `audit --fix` takes it for every staffer that drifted."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops import staff as staff_ops
from ..ops.common import Logged
from ..plan import Plan
from ..vocabulary import Relation
from .base import SessionAction
from .permissions import Relations


class SetStaffName(SessionAction):
    """On a staffer (claudestra.session.Staffer), whose staff file it changes."""

    verb = "fix-name"
    # Who may rename the staffer, and the staffer itself: its staff file is its own to keep.
    who = Relations(
        frozenset(
            {
                Relation.USER,
                Relation.SELF,
                Relation.MANAGER,
                Relation.D_MANAGER,
                Relation.D_UNMANAGED,
                Relation.D_MANAGED,
            }
        )
    )
    needs = ["transcript-ids"]  # the title its name follows is read from the transcript
    reversible = True

    def __init__(self, staffer):
        super().__init__(staffer)
        self.before: str | None = None

    @property
    def staffer(self):
        return self.object

    def check(self) -> None:
        st = self.staffer
        if not st.here:
            raise Refused(f"{st.id} has no transcript on this machine")
        if not st.name or st.name == st.staff_name:  # staff_name refuses one no longer on the staff
            raise Unchanged(f"{st.staff_name!r} already matches its session's title")
        if clash := next((f for f in self.context.trust.staff if f.name == st.name and f.session != st.id), None):
            raise Refused(f"the staffer {clash.session} is already named {st.name!r}; rename one of them first")

    def plan(self) -> Plan:
        """The facts are the name its staff file has and the one it gets."""
        st = self.staffer
        return Plan.of(
            [f"staff file {st.staff_file.file.name}: name {st.staff_name!r} -> {st.name!r}, its session's title"],
            (st.staff_name, st.name),
        )

    def apply(self, plan: Plan) -> None:
        _, new = plan.facts
        self.before = staff_ops.set_name(self.staffer.staff_file.file, new)

    def logged(self, plan: Plan, result: None) -> Logged:
        old, new = plan.facts
        return Logged(self.staffer.id, f"{old!r} -> {new!r}")

    def undo(self) -> None:
        staff_ops.restore(self.staffer.staff_file.file, self.before)
        self.context.refresh()
