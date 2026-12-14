"""`claudestra trash purge`: delete trash entries for good, the ones named or every one the filters pass: older
than some days, left behind when their session moved to another machine (to any, or to the ones given), or a
staffer's old session that its rotation trashed. The
user's; purging only copies left behind by a move, for a device scope the user allows it in trust.yaml's
`permissions` (`trash purge:moved-copies`), since the session lives on elsewhere."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused
from ..ops import trash as trash_ops
from ..ops.common import Logged
from ..plan import Did, Plan
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds, SubRule


def only_moved_copies(action: Purge) -> bool:
    """Whether the purge is chosen by where the copies went, and names no entry."""
    choice = action.choice
    return not choice.names and bool(choice.moved or choice.moved_to)


class Purge(Action):
    verb = "trash purge"
    who = Kinds(frozenset({Kind.HUMAN}))
    sub_rules = (
        SubRule(
            verb,
            key="moved-copies",
            label="of only the copies a move to another machine left behind",
            rule=Kinds(frozenset({Kind.HUMAN}), frozenset({Kind.DEVICE})),
            when=only_moved_copies,
        ),
    )
    needs: list[str] = []

    def __init__(self, choice: trash_ops.Choice):
        super().__init__()
        self.choice = choice
        self.doomed: list[Path] = []

    def check(self) -> None:
        known = {h.lower() for h in self.context.trust.machines}
        if unknown := [h for h in self.choice.moved_to if h.lower() not in known]:
            raise Refused(f"--moved-to: trust.yaml names no machine {', '.join(unknown)}")
        self.doomed = trash_ops.purgeable(self.context.fs, self.choice)

    def plan(self) -> Plan:
        manifests = dict(trash_ops.entries(self.context.fs))
        out = []
        for e in self.doomed:
            mf = manifests.get(e)
            title = (mf.title or "-") if mf else "(no manifest)"
            reason = trash_ops.why(mf)
            out.append(f"delete {e.name}  {title}" + (f"  ({reason})" if reason else ""))
        return Plan.of(out, tuple(self.doomed))

    def apply(self, plan: Plan) -> Did:
        return Did.of(trash_ops.purge(self.context.fs, list(plan.facts)))

    def logged(self, plan: Plan, result: Did) -> Logged:
        return Logged("", ", ".join(e.name for e in plan.facts))
