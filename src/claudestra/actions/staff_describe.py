"""`claudestra staff describe`: change what a staffer's staff file says it works on. Whoever may hire the staffer
may describe it, since stating a specialist's work is part of supervising it, and so may the staffer
itself; only the description line changes, and claudestra writes it, since staff.d/ is claudestra's to
write (docs/architecture.md §6.2)."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops import staff as staff_ops
from ..ops.common import Logged
from ..plan import Plan
from ..vocabulary import Relation
from .base import SessionAction
from .permissions import Relations


class Describe(SessionAction):
    """On a staffer (claudestra.session.Staffer), whose staff file it changes."""

    verb = "staff describe"
    who = Relations(
        frozenset({Relation.USER, Relation.SELF, Relation.MANAGER, Relation.D_UNMANAGED})
    )  # as for hire, and the staffer itself
    needs = []
    reversible = True

    def __init__(self, staffer, description: str):
        super().__init__(staffer)
        self.description = description.strip()
        self.before: str | None = None

    @property
    def staffer(self):
        return self.object

    def check(self) -> None:
        if not self.description:
            raise Refused("a description says what the staffer works on, so it cannot be empty")
        if self.description == self.staffer.staff_file.description:  # refuses one no longer on the staff
            raise Unchanged(f"{self.staffer.staff_name!r} already has that description")

    def plan(self) -> Plan:
        """The facts are the description it has and the one it gets."""
        sf = self.staffer.staff_file
        return Plan.of(
            [f"staff file {sf.file.name}: description {sf.description!r} -> {self.description!r}"],
            (sf.description, self.description),
        )

    def apply(self, plan: Plan) -> None:
        _, new = plan.facts
        self.before = staff_ops.set_description(self.staffer.staff_file.file, new)

    def logged(self, plan: Plan, result: None) -> Logged:
        old, new = plan.facts
        return Logged(self.staffer.id, f"{old!r} -> {new!r}")

    def undo(self) -> None:
        staff_ops.restore(self.staffer.staff_file.file, self.before)
        self.context.refresh()
