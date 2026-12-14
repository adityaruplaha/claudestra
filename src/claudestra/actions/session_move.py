"""`claudestra session move`: refile a stopped session under another folder on this machine, as if it had always
run there: every store goes with it, and its cwd fields are rewritten (ops/move.py)."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused
from ..ops import memory as memory_ops
from ..ops import move as move_ops
from ..ops.common import Logged
from ..plan import Plan
from ..vocabulary import Relation
from .base import FS_CHECKS, SessionAction
from .permissions import Relations


class Move(SessionAction):
    verb = "session move"
    who = Relations(frozenset({Relation.USER, Relation.D_MANAGER}))
    reversible = True
    needs = [*FS_CHECKS, "jobs"]  # it rewrites a background job's state as well

    def __init__(self, session, dest: Path, src: Path | None = None, exact: bool = False, copy_memory: bool = False):
        super().__init__(session)
        self.dest, self.src, self.exact, self.copy_memory = dest, src, exact, copy_memory
        self.move: move_ops.MovePlan | None = None
        self.backups: Path | None = None  # where the files it rewrote are backed up, once it has run
        self.moved: move_ops.MovePlan | None = None  # the move it made, which undo() makes the other way
        self.memory: list[tuple[str, list[str]]] = []  # (source slug, files to copy into the destination's)

    def check(self) -> None:
        c, r = self.context, self.session.record
        if r is None:
            raise Refused(f"{self.session.id} has no transcript on this machine")
        self.move = move_ops.plan(c.fs, c.machine.hostname, c.trust, r, self.dest, self.src, self.exact)
        self.memory = []
        if self.copy_memory:
            have = memory_ops.local(c.fs, self.move.dest_slug)
            for slug in r.homes:
                if slug != self.move.dest_slug and (names := memory_ops.plan(memory_ops.local(c.fs, slug), have)):
                    self.memory.append((slug, names))

    def plan(self) -> Plan:
        """The facts are the move, and the memory files copied with it."""
        out = self.move.describe(self.context.fs.home)
        out += [f"  memory {len(n)} files from {slug}, added to {self.move.dest_slug}'s" for slug, n in self.memory]
        if self.copy_memory and not self.memory:
            out.append("  memory: nothing to copy")
        return Plan.of(out, (self.move, tuple((slug, tuple(names)) for slug, names in self.memory)))

    def apply(self, plan: Plan) -> None:
        c = self.context
        move, memory = plan.facts
        self.moved = move
        self.backups = move_ops.apply(c.fs, c.machine.hostname, move)
        for slug, names in memory:  # copied, not moved: sessions left there may still read it
            memory_ops.copy_here(c.fs, slug, move.dest_slug, list(names))

    def logged(self, plan: Plan, result: None) -> Logged:
        move, _ = plan.facts
        return Logged(self.session.id, f"{move.session.homes[0]} -> {move.dest_slug}; backups in {self.backups}")

    def undo(self) -> None:
        """Move it back to the folder it came from."""
        back = Move(self.session, self.moved.src_folder, self.moved.dest_folder, self.exact)
        back.check()
        back.apply(back.plan())
        self.context.refresh()
