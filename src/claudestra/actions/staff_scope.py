"""`claudestra staff scope`: give a staffer a scope, or clear it. The user's; on its own machine, a device scope's
where the user allows it in trust.yaml's `permissions`: folder scope for a specialist, and clearing a manager's.
Device scope is the user's alone to give, and to take away."""

from __future__ import annotations

from ..claude_fs import UUID
from ..errors import Refused, Unchanged
from ..ops import trust_file
from ..session import Session
from ..vocabulary import Kind, Relation, Scope
from .base import Action
from .permissions import Relations, on_this_machine, require_kind


class StaffScope(Action):
    """A staffer's scope becomes `scope`, or with None, it has none."""

    verb = "staff scope"
    who = Relations(
        frozenset({Relation.USER}), frozenset({Relation.D_UNMANAGED, Relation.D_MANAGED, Relation.D_MANAGER})
    )
    needs: list[str] = []
    reversible = True

    def __init__(self, session_id: str, scope: Scope | None):
        super().__init__(session_id)
        self.scope = scope
        self.before: str | None = None

    @property
    def session(self) -> Session:
        """The staffer it is about, which its rule asks the subject's relation to."""
        return self.context.session(self.object)

    def check(self) -> None:
        c, sid = self.context, self.object
        if not UUID.match(sid):
            raise Refused(f"{sid!r} is not a full session ID")
        if c.trust.staff_file(sid) is None:
            raise Refused(f"{sid} is not on the staff; a scope is a staffer's, so hire it first")
        if c.trust.scopes.get(sid) == self.scope:
            raise Unchanged(f"{sid} has {f'{self.scope} scope' if self.scope else 'no scope'} already")

    def authorize(self) -> None:
        if Scope.DEVICE in (self.scope, self.context.trust.scopes.get(self.object)):
            require_kind("giving or taking away device scope", self.subject, frozenset({Kind.HUMAN}))
        super().authorize()
        on_this_machine(self, self.object)

    def describe(self) -> list[str]:
        sid = self.object
        was = self.context.trust.scopes.get(sid)
        who = f"{sid} ({self.context.name_of(sid) or '-'})"
        if self.scope is None:
            return [f"trust.yaml: {who} loses its {was} scope"]
        return [f"trust.yaml: {who} gets {self.scope} scope" + (f", was {was}" if was else "")]

    def run(self) -> None:
        def edit(raw: dict) -> None:
            entry = raw["sessions"].setdefault(self.object, {})
            if self.scope is None:
                entry.pop("scope")  # its tags, if any, stay
            else:
                entry["scope"] = self.scope

        c = self.context
        self.before = trust_file.change(c.trust.trust_file, edit, c.name_of)

    def undo(self) -> None:
        trust_file.restore(self.context.trust.trust_file, self.before)
        self.context.refresh()
