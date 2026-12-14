"""`claudestra uninstall`: take out what claudestra put on this machine outside its own package, so that
removing it leaves nothing broken behind: the guard (whose hook would otherwise name a Python that is gone),
shell completion, and the login unit. The user's alone, since it takes protection away.

It keeps the config folder, which is the user's record of their staff and may be shared with other
machines, and Remote Control, which is a setting of the user's own; and it says how to remove the plugin,
which would otherwise put the guard back when the next session starts, and the CLI itself.
"""

from __future__ import annotations

from ..ops import completion, guard, unit
from ..plan import Did, Plan, note, same
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class Uninstall(Action):
    verb = "uninstall"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []

    def plan(self) -> Plan:
        """The facts are whether the login unit goes, what taking the guard out takes, and each step that
        removes completion."""
        c = self.context
        the_unit = unit.plan_uninstall(c.paths.unit)
        the_guard = guard.plan_uninstall(c.fs, c.trust.config)
        steps = completion.plan_uninstall(c.fs.home)
        would = [*the_unit, *(f"would {x}" for x in the_guard.orders()), *guard.root_owned()]
        would += [f"would {step.order}" for step in steps]
        return Plan(
            (
                *(Plan.of(would).items or (same("nothing of claudestra's is installed outside its package"),)),
                note(f"kept: the config folder, {c.trust.config}, and Remote Control in Claude Code's settings"),
            ),
            (bool(the_unit), the_guard, tuple(steps)),
        )

    def apply(self, plan: Plan) -> Did:
        _, the_guard, steps = plan.facts
        done = unit.uninstall(self.context.paths.unit)
        guard.uninstall(the_guard)
        done += [*the_guard.orders(), *guard.root_owned()]
        completion.carry_out(list(steps))
        done += [step.order for step in steps]
        return Did.of(
            [
                *done,
                "now disable the claudestra plugin (`/plugin`), or it puts the guard back when the next session starts,",
                "and remove the CLI with `uv tool uninstall claudestra`",
            ]
        )
