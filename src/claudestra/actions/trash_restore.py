"""`claudestra trash restore`: put a trashed session back where it came from. The user's and a device scope's;
a manager's, for a session that worked in its folder, where the user allows it in trust.yaml's `permissions`
(`restore a specialist`)."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused
from ..ops import trash as trash_ops
from ..ops.common import Logged
from ..plan import Did, Plan
from ..session import Session
from ..vocabulary import Kind, Relation
from .base import Action
from .permissions import ByFolder, Kinds, SubRule

SPECIALIST = "restore a specialist"
# A manager, over a session that worked in its folder, where the config allows it; no one, by default.
BY_ITS_MANAGER = ByFolder(frozenset(), frozenset({Relation.MANAGER}))


def by_a_manager_the_config_allows(action: Restore) -> bool:
    """Whether a folder scope asks, and the config lets a manager restore."""
    return action.subject.kind == Kind.FOLDER and bool(BY_ITS_MANAGER.effective(SPECIALIST))


class Restore(Action):
    verb = "trash restore"
    who = Kinds(frozenset({Kind.HUMAN, Kind.DEVICE}))
    sub_rules = (
        SubRule(verb, key=SPECIALIST, label=SPECIALIST, rule=BY_ITS_MANAGER, when=by_a_manager_the_config_allows),
    )
    needs: list[str] = []

    def __init__(self, entry: str):
        super().__init__(entry)
        self.restoring: trash_ops.Restore | None = None

    @property
    def session(self) -> Session:
        """The session the entry holds."""
        return Session(trash_ops.find_entry(self.context.fs, self.object)[1].session_id)

    @property
    def folder_here(self) -> Path:
        """The folder the session worked in, which decides which manager may restore it (ByFolder)."""
        c = self.context
        _, mf = trash_ops.find_entry(c.fs, self.object)
        transcripts = [Path(mv.to) for mv in mf.moves if mv.origin.endswith(".jsonl")]
        cwd = next((w for t in transcripts if t.is_file() and (w := c.fs.first_cwd(t))), None)
        if cwd is None:
            raise Refused(f"the trash entry for {mf.session_id} does not say which folder it worked in")
        return Path(cwd)

    def check(self) -> None:
        self.restoring = trash_ops.plan_restore(self.context.fs, self.object)

    def plan(self) -> Plan:
        return Plan.of(self.restoring.describe(), self.restoring)

    def apply(self, plan: Plan) -> Did:
        return Did.of(trash_ops.restore(plan.facts))

    def logged(self, plan: Plan, result: Did) -> Logged:
        return Logged(plan.facts.manifest.session_id, plan.facts.entry.name)
