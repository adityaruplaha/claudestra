"""`claudestra preferences set`: set one of the user's preferences, the user's alone (docs/architecture.md §6.6)."""

from __future__ import annotations

from ..ops import preferences as prefs
from ..ops.common import Logged
from ..plan import Plan
from ..preferences import PREFERENCES
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class SetPreference(Action):
    verb = "preferences set"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []
    reversible = True

    def __init__(self, key: str, value: str | int):
        super().__init__(key)
        self.value = value
        self.before: str | None = None

    def check(self) -> None:
        prefs.check(self.object, self.value)

    def plan(self) -> Plan:
        """The facts are the value it is set to."""
        meaning = PREFERENCES[self.object].means(self.value)
        return Plan.of(
            [f"{prefs.path(self.context.trust.config)}: {self.object} = {self.value} ({meaning})"], self.value
        )

    def apply(self, plan: Plan) -> None:
        self.before = prefs.save(self.context.trust.config, self.object, plan.facts)

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged("", f"{self.object} = {plan.facts}")

    def undo(self) -> None:
        prefs.restore(self.context.trust.config, self.before)
