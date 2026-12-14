"""`claudestra trash purge`: delete trash entries for good, the ones named or every one the filters pass: older
than some days, left behind when their session moved to another machine (to any, or to the ones given), or a
staffer's old session that its rotation trashed. The user's; two cases of it, for a device scope the user allows
them in trust.yaml's `permissions`, since nothing is lost that is kept elsewhere: purging only copies left behind by
a move (`trash purge (moved copies)`), whose session lives on on another machine, and purging only the old sessions
rotations trashed (`trash purge (rotated sessions)`), whose staffers live on in new ones."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused
from ..ops import trash as trash_ops
from ..ops.common import Logged
from ..plan import Did, Plan
from ..vocabulary import Case, Kind
from .base import Action
from .permissions import CaseRule, Kinds


def only_moved_copies(action: Purge) -> bool:
    """Whether the purge is chosen by where the copies went, and names no entry."""
    choice = action.choice
    return not choice.names and bool(choice.moved or choice.moved_to)


def only_rotated_sessions(action: Purge) -> bool:
    """Whether every entry the purge would delete is an old session a rotation trashed: chosen by `--rotated`, which
    passes only those, or named, each of them one."""
    if action.choice.rotated:
        return True
    manifests = dict(trash_ops.entries(action.context.fs))
    return bool(action.doomed) and all(trash_ops.rotated_to(manifests.get(e)) is not None for e in action.doomed)


# A device scope, where the config allows it; the user alone, by default.
BY_DEVICE = Kinds(frozenset({Kind.HUMAN}), frozenset({Kind.DEVICE}))


class Purge(Action):
    verb = "trash purge"
    who = Kinds(frozenset({Kind.HUMAN}))
    # An entry is left behind by a move or trashed by a rotation, never both, so both cases hold only for a purge
    # given --moved and --rotated together, which deletes nothing; the first of them, moved copies, decides it.
    cases = (
        CaseRule(
            verb,
            Case.MOVED_COPIES,
            about="only the copies a move to another machine left behind",
            rule=BY_DEVICE,
            when=only_moved_copies,
        ),
        CaseRule(
            verb,
            Case.ROTATED_SESSIONS,
            about="only the old sessions a staffer's rotation left behind",
            rule=BY_DEVICE,
            when=only_rotated_sessions,
        ),
    )
    needs = []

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
