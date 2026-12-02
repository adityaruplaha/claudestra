"""`claudestra trust revoke`: take a session's scope away. The user's; a manager's folder scope, on its own
machine, for a device scope the user allows it in trust.yaml's `permissions`."""

from __future__ import annotations

from ..caller import Refused
from ..ops import trust_file
from .base import Action
from .permissions import D_MANAGER, USER, Relations, on_this_machine


class TrustRevoke(Action):
    verb = "trust revoke"
    who = Relations(frozenset({USER}), frozenset({D_MANAGER}))
    needs: list[str] = []
    reversible = True

    def __init__(self, session_id: str):
        super().__init__(session_id)
        self.before: str | None = None

    def check(self) -> None:
        if self.context.trust.scopes.get(self.object) is None:
            raise Refused(f"{self.object} has no scope to revoke")

    def authorize(self) -> None:
        super().authorize()
        on_this_machine(self, self.object)

    def describe(self) -> list[str]:
        sid = self.object
        return [
            f"trust.yaml: {sid} ({self.context.name_of(sid) or '-'}) loses its {self.context.trust.scopes.get(sid)} scope"
        ]

    def run(self) -> None:
        c = self.context
        self.before = trust_file.change(
            c.trust.trust_file, lambda raw: raw["sessions"][self.object].pop("scope"), c.name_of
        )  # its tags, if any, stay

    def undo(self) -> None:
        trust_file.restore(self.context.trust.trust_file, self.before)
        self.context.refresh()
