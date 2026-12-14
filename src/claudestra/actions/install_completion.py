"""`claudestra install completion`: shell completion for `claudestra` and `clost` (ops/completion.py).

It only adds completion to the user's own shell, so anyone may run it, a session or the plugin included."""

from __future__ import annotations

from ..errors import Refused
from ..ops import completion
from ..plan import Did, Plan, same
from .base import Action
from .permissions import Anyone


class InstallCompletion(Action):
    verb = "install completion"
    who = Anyone("it only adds completion to the user's shell")
    needs = []

    def __init__(self, shell: str | None = None):
        super().__init__(shell or completion.user_shell())

    def check(self) -> None:
        if self.object not in completion.SHELLS:
            raise Refused(
                f"no completion for {self.object or 'this shell'}; name one of {', '.join(completion.SHELLS)}"
            )

    def plan(self) -> Plan:
        """The facts are each file written."""
        changes = completion.plan_install(self.object, self.context.fs.home)
        lines = [f"would {change.order}" for change in changes] or [same(f"completion for {self.object} is in place")]
        return Plan.of(lines, tuple(changes))

    def apply(self, plan: Plan) -> Did:
        completion.carry_out(list(plan.facts))
        return Did.of([change.order for change in plan.facts] or [f"completion for {self.object} is in place"])
