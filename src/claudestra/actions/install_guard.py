"""`claudestra install guard`: the deny rules and the hook that keep sessions out of claudestra's config.

It only adds protection, so anyone may run it, a session or the plugin's `SessionStart` hook included, and it
asks nothing of the caller: no subject is identified and no preamble is run, since a config with errors or
a machine trust.yaml does not yet describe needs the guard as much as any. Nothing takes it away.
"""

from __future__ import annotations

from ..ops import guard as guard_ops
from ..plan import Did, Plan, same
from .base import Action
from .permissions import Anyone


class InstallGuard(Action):
    verb = "install guard"
    who = Anyone("it only adds protection")
    needs: list[str] = []
    asks_who = False  # the plugin runs it as each session starts, whoever that is and whatever the config holds

    def plan(self) -> Plan:
        """The facts are what putting the guard in place takes."""
        install = guard_ops.plan(self.context.fs, self.context.trust.config)
        return Plan.of(install.describe() if install.needed else [same(install.describe()[0])], install)

    def apply(self, plan: Plan) -> Did:
        """The plan was shown before it ran, so it says only that it is done."""
        guard_ops.install(plan.facts)
        return Did(("the guard is in place",))
