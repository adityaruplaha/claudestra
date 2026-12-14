"""`claudestra open-items update`: change an open item's title, description, state, what it waits on or where it
is tracked. Its manager's, or the user's; a specialist reports to its manager instead."""

from __future__ import annotations

from ..context import Context
from ..errors import Refused
from ..ops import open_items as items_ops
from ..ops.common import Logged
from ..plan import Plan
from ..schema import OpenItem
from ..session import Session
from ..vocabulary import ItemState, Relation
from .base import SessionAction
from .permissions import Relations

CHANGEABLE = ("title", "description", "state", "waiting_on", "where")


class OpenItemUpdate(SessionAction):
    """On the manager that holds the item, found from the item's ULID."""

    verb = "open-items update"
    who = Relations(frozenset({Relation.USER, Relation.SELF}))
    needs: list[str] = []
    reversible = True

    def __init__(self, ulid: str, fields: dict):
        owner, item = items_ops.find(Context.current().trust.config, ulid)
        super().__init__(Session(owner))
        self.ulid, self.fields = item.id, {k: v for k, v in fields.items() if v is not None}
        self.before: str | None = None
        self.new: OpenItem | None = None

    def check(self) -> None:
        c = self.context
        if why := items_ops.owner_problem(c.trust, c.model.sessions, self.session.id):
            raise Refused(why)
        if not self.fields:
            raise Refused(f"say what changes: {', '.join('--' + k.replace('_', '-') for k in CHANGEABLE)}")
        item = next((i for i in items_ops.read(c.trust.config, self.session.id) if i.id == self.ulid), None)
        if item is None:
            raise Refused(f"{self.ulid} is no longer among the open items of {self.label!r}")
        new: dict[str, str | None] = {}
        for k, v in self.fields.items():
            v = v.strip()
            if k == "title" and not v:
                raise Refused("an open item needs a title")
            if k == "state" and v not in ItemState:
                raise Refused(f"state is one of {', '.join(ItemState)}")
            new[k] = items_ops.resolve_wait(c.trust, v) if k == "waiting_on" else ItemState(v) if k == "state" else v
        self.new = item.model_copy(update=new)

    def plan(self) -> Plan:
        """The facts are the item as it is once updated."""
        what = ", ".join(f"{k} {getattr(self.new, k) or '-'}" for k in self.fields)
        return Plan.of([f"update open item {self.ulid[-items_ops.SHORT :]} of {self.label!r}: {what}"], self.new)

    def apply(self, plan: Plan) -> None:
        c, new = self.context, plan.facts
        items = [new if i.id == new.id else i for i in items_ops.read(c.trust.config, self.session.id)]
        self.before = items_ops.write(c.trust.config, self.session.id, items)

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged(self.session.id, f"{self.ulid} {', '.join(self.fields)}")

    def undo(self) -> None:
        items_ops.restore(self.context.trust.config, self.session.id, self.before)
