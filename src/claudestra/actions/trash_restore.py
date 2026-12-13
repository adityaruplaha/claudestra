"""`claudestra trash restore`: put a trashed session back where it came from. The user's and a device scope's;
a manager's, for a session that worked in its folder, where the user allows it in trust.yaml's `permissions`
(`restore a specialist`)."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused
from ..ops import trash as trash_ops
from ..vocabulary import Kind, Relation
from .base import Action
from .permissions import Kinds, Relations, relation_to_folder, require_on_session


class Restore(Action):
    verb = "trash restore"
    who = Kinds(frozenset({Kind.HUMAN, Kind.DEVICE}))
    specialist = Relations(frozenset(), frozenset({Relation.MANAGER}), key="restore a specialist")
    also = (specialist,)
    needs: list[str] = []

    def __init__(self, entry: str):
        super().__init__(entry)
        self.would: list[str] = []

    def authorize(self) -> None:
        try:
            super().authorize()
        except Refused:
            if self.subject.kind != Kind.FOLDER or not self.specialist.effective(""):
                raise
            self._as_manager()

    def _as_manager(self) -> None:
        """A manager may restore a session that worked in its folder, where the config allows it."""
        c = self.context
        _, mf = trash_ops.find_entry(c.fs, self.object)
        sid = str(mf.get("session_id"))
        transcripts = [Path(mv["to"]) for mv in mf.get("moves", []) if str(mv.get("from", "")).endswith(".jsonl")]
        cwd = next((w for t in transcripts if t.is_file() and (w := c.fs.first_cwd(t))), None)
        if cwd is None:
            raise Refused(f"the trash entry for {sid} does not say which folder it worked in")
        rel = relation_to_folder(self.subject, Path(cwd), sid)
        from ..session import Session

        require_on_session(self.specialist.key, self.subject, Session(sid), self.specialist.effective(""), rel)

    def check(self) -> None:
        self.would = trash_ops.restore(self.context.fs, self.subject, self.object, dry=True)

    def describe(self) -> list[str]:
        return self.would

    def run(self) -> list[str]:
        return trash_ops.restore(self.context.fs, self.subject, self.object, dry=False)
