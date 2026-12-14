"""`claudestra session attach`: join claudestra's tmux session, at one session's window if one is named. The
user's alone; it replaces this process with tmux."""

from __future__ import annotations

from ..errors import Refused
from ..ops.common import Logged
from ..plan import Plan
from ..runners import TMUX_SESSION
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class Attach(Action):
    verb = "session attach"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []
    locks = False  # this process becomes tmux, which would hold the lock for as long as the user is attached

    def __init__(self, session_id: str | None = None, name: str | None = None):
        super().__init__(session_id)
        self.name = name or session_id
        self.window: str | None = None

    def check(self) -> None:
        if self.object is None:
            return
        w = self.context.tmux.window(self.object)
        if w is None:
            raise Refused(f"{self.name!r} has no window in claudestra's tmux; start it with `claudestra session start`")
        self.window = w.id

    def plan(self) -> Plan:
        at = f", at {self.name}'s window" if self.object else ""
        return Plan.of([f"attach to tmux session {TMUX_SESSION}{at}"], self.window)

    @property
    def about(self) -> str:
        return self.object or ""

    def apply(self, plan: Plan) -> None:
        self.context.tmux.attach(plan.facts)

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged(self.about, f"tmux session {TMUX_SESSION}")
