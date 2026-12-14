"""`claudestra session start`: resume a session in claudestra's tmux, with Remote Control on.

Any session whose folder is known can be started. A staffer runs by its name on the staff, from the
folder its staff file gives; any other session by its title, from the folder it is filed under. Who
may start which is the relation's: a session off the staff is the user's alone.

A staffer with a rotation pending (`claudestra staff rotate`) is not resumed: its start carries the rotation out,
and the new session it begins takes the staffer's place. `session restart` and `claudestra autostart` start
through this action, so they do the same.
"""

from __future__ import annotations

from ..context import Context
from ..ops.common import log
from ..runners import Launch, sentence
from ..runners import tmux as runner
from ..vocabulary import Outcome, Relation
from .base import SessionAction
from .permissions import Relations
from .staff_rotate import Rotation


def launch(session) -> Launch:
    """How to run the session: a staffer's from its staff file, any other's from where it is filed."""
    c = Context.current()
    return c.staffer(session.id).launch if session.on_staff else session.launch


class Start(SessionAction):
    verb = "session start"
    who = Relations(
        frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED, Relation.LOGIN_AUTOSTART})
    )
    needs = ["pid-files", "proc-start", "slug-rule", "remote-control"]

    def __init__(self, session):
        super().__init__(session)
        self.rotation: Rotation | None = None  # the rotation it carries out, for a staffer with one pending

    def check(self) -> None:
        launch(self.session)  # refuses a session whose folder is not known
        st = self.context.staffer(self.session.id) if self.session.on_staff else None
        if st is None or st.staff_file.pending_rotation is None:
            self.rotation = None
            return
        self.rotation = self.rotation or Rotation(self, st)
        self.rotation.check()

    def describe(self) -> list[str]:
        c = self.context
        if self.rotation is not None:
            return self.rotation.describe()
        would = runner.start(c.fs, c.machine.hostname, c.tmux, launch(self.session), c.claude, dry=True)
        return [sentence(would)]

    def run(self) -> str:
        if self.rotation is not None:
            return self.rotation.run()
        c = self.context
        result = runner.start(c.fs, c.machine.hostname, c.tmux, launch(self.session), c.claude, dry=False)
        line = sentence(result)
        if result.kind in (Outcome.STARTED, Outcome.UNCONFIRMED, Outcome.EXITED):
            log(self.subject, "start", self.session.id, line, result.kind)
        return line
