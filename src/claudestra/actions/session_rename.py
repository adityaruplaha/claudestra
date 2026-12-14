"""`claudestra session rename`: rename a session as /rename does inside one.

A stopped session's files are written as /rename writes them (ops/rename.py). A running Claude Code
re-appends its own title records, and the last one wins, so a running staffer in claudestra's tmux has
/rename typed into its window instead. A staffer's staff file follows, changing only its name line.
"""

from __future__ import annotations

from ..errors import Refused
from ..ops import rename as rename_ops
from ..ops import staff as staff_ops
from ..ops.common import Logged, refuse_if_running
from ..plan import Plan
from ..runners import tmux as runner
from ..vocabulary import Relation
from .base import FS_CHECKS, SessionAction
from .permissions import Relations


class Rename(SessionAction):
    verb = "session rename"
    who = Relations(
        frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED, Relation.D_MANAGED})
    )
    needs = FS_CHECKS
    reversible = True

    def __init__(self, session, name: str):
        super().__init__(session)
        self.name = name
        self.new = self.window = None
        self.old: str | None = None  # the session's title before, and its staff file's name before
        self.old_staff_name: str | None = None

    def check(self) -> None:
        c, s = self.context, self.session
        r = s.record
        if r is None:
            raise Refused(f"{s.id} has no transcript on this machine")
        self.new = rename_ops.check(c.trust, r, self.name)
        self.window = None
        if r.runs:
            self.window = runner.window_to_type_into(c.fs, c.tmux, s.id)
        else:
            refuse_if_running(c.fs, r)

    @property
    def staffer(self):
        """The session as a staffer, if it is on the staff, whose staff file's name follows."""
        s = self.session
        return self.context.staffer(s.id) if s.on_staff else None

    def plan(self) -> Plan:
        """The facts are the title it has, the one it gets, and the window that is typed into, if it runs."""
        s, st = self.session, self.staffer
        how = f", by typing /rename into its window {self.window.id}" if self.window else ""
        staff_file = f" (and its staff file {st.staff_file.file.name})" if st else ""
        return Plan.of(
            [f"rename {s.id}: {s.name!r} -> {self.new!r}{how}{staff_file}"],
            (s.name, self.new, self.window.id if self.window else None),
        )

    def apply(self, plan: Plan) -> None:
        c, s, st = self.context, self.session, self.staffer
        _, new, _ = plan.facts
        self.old, self.old_staff_name = s.name, st.staff_name if st else None
        if self.window is None:
            rename_ops.write(c.fs, s.record, new)
            return
        title = s.transcript.parent / s.id / "custom-title.json"
        runner.rename_in_window(c.fs, c.tmux, s.id, title, self.window, new)
        if st:
            staff_ops.set_name(st.staff_file.file, new)

    def logged(self, plan: Plan, result: None) -> Logged:
        old, new, window = plan.facts
        return Logged(self.session.id, f"{old!r} -> {new!r}" + (f" (typed into {window})" if window else ""))

    def undo(self) -> None:
        """Put the session's title back, and its staff file's name, each to what it was."""
        if self.old is None:
            return
        staff_name = self.old_staff_name
        self.name = self.old
        self.check()
        self.apply(self.plan())
        self.context.refresh()
        if staff_name is not None and (st := self.staffer) is not None:
            staff_ops.set_name(st.staff_file.file, staff_name)
            self.context.refresh()
