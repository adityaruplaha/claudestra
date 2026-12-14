"""`claudestra session type`: type one line into a staffer running in claudestra's tmux, and press Enter.

Refused while the staffer is mid-turn or its prompt holds unsent text, so nothing anyone was writing is
sent or overwritten; a dimmed suggestion does not count, since typing replaces it.
"""

from __future__ import annotations

from ..ops.common import Logged
from ..plan import Plan
from ..runners import tmux as runner
from ..vocabulary import Relation
from .base import SessionAction
from .permissions import Relations


class Type(SessionAction):
    verb = "session type"
    who = Relations(
        frozenset(
            {
                Relation.USER,
                Relation.MANAGER,
                Relation.D_MANAGER,
                Relation.D_UNMANAGED,
                Relation.D_MANAGED,
                Relation.D_DEVICE,
            }
        )
    )
    needs = ["pid-files", "proc-start"]

    def __init__(self, session, text: str):
        super().__init__(session)
        self.text = text
        self.window: runner.Window  # found by check()

    def check(self) -> None:
        runner.check_text(self.text)
        self.window = runner.window_to_type_into(self.context.fs, self.context.tmux, self.session.id)

    def plan(self) -> Plan:
        """The facts are the window and the text typed into it."""
        return Plan.of(
            [f"type into {self.label} ({self.session.id[:8]}, window {self.window.id}): {self.text}"],
            (self.window, self.text),
        )

    def apply(self, plan: Plan) -> None:
        window, text = plan.facts
        runner.type_into(self.context.fs, self.context.tmux, self.session.id, window, text)

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged(self.session.id, self.text)
