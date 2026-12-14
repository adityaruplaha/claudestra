"""`claudestra trash add`: move a stopped session to the trash, every store with it; `restore` puts it back."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused
from ..ops import trash as trash_ops
from ..ops.common import Logged
from ..plan import Plan
from ..vocabulary import Relation, Tag
from .base import FS_CHECKS, SessionAction
from .permissions import Relations, require_user_if_tagged


class Trash(SessionAction):
    verb = "trash add"
    who = Relations(frozenset({Relation.USER, Relation.D_OTHER}))
    needs = FS_CHECKS

    def __init__(self, session, recent_minutes: float = 10.0):
        super().__init__(session)
        self.recent_minutes = recent_minutes
        self.stores: trash_ops.Plan  # made by check()

    def check(self) -> None:
        c, r = self.context, self.session.record
        if r is None:
            raise Refused(f"{self.session.id} has no transcript on this machine")
        if self.session.on_staff:
            raise Refused(f"{self.context.name_of(self.session.id)!r} is on the staff; dismiss it first")
        self.stores = trash_ops.plan(c.fs, c.trust, r, self.recent_minutes)

    def authorize(self) -> None:
        super().authorize()
        require_user_if_tagged("trashing", self, self.session, Tag.NO_TRASH)

    def plan(self) -> Plan:
        p = self.stores
        return Plan.of(
            [f"trash {p.session.session_id} ({p.session.name or '-'}): {len(p.items)} stores, {p.bytes / 1e6:.2f} MB"],
            p,
        )

    def apply(self, plan: Plan) -> Path:
        return trash_ops.apply(self.context.fs, plan.facts)

    def logged(self, plan: Plan, result: Path) -> Logged:
        return Logged(self.session.id, result.name)
