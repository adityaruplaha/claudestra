"""`claudestra install login-unit`: the login unit that starts this machine's autostart staffers. The user's alone."""

from __future__ import annotations

from ..ops import unit as unit_ops
from ..plan import Did, Plan, same
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class InstallUnit(Action):
    verb = "install login-unit"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []

    def plan(self) -> Plan:
        """The facts are what installing the unit takes: its file written, the unit enabled, both or neither."""
        install = unit_ops.plan_install(self.context.paths.unit)
        return Plan.of(install.describe() if install.needed else [same(install.describe()[0])], install)

    def apply(self, plan: Plan) -> Did:
        return Did.of(unit_ops.install(plan.facts))
