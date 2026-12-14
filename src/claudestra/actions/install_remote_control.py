"""`claudestra install remote-control`: Remote Control on for every session, in Claude Code's user settings.

claudestra requires it (docs/architecture.md §7.1), and `claudestra doctor remote-control` offers it. Turning it on
lets every session on the machine be reached and driven through the user's account, so it is the user's alone.
"""

from __future__ import annotations

from ..ops import remote_control
from ..plan import Did, Plan, same
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class EnableRemoteControl(Action):
    verb = "install remote-control"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []

    def plan(self) -> Plan:
        """The facts are the settings file, and what it holds once Remote Control is on in it."""
        path, settings = remote_control.plan_enable(self.context.fs)
        if settings is None:
            return Plan.of([same(f"Remote Control is on for every session in {path}")], (path, None))
        return Plan.of([f"would set {remote_control.KEY}: true in {path}"], (path, settings))

    def apply(self, plan: Plan) -> Did:
        """The plan was shown before it ran, so it says only that it is done."""
        path, settings = plan.facts
        if settings is not None:
            remote_control.enable(path, settings)
        return Did(("Remote Control is on for every session",))
