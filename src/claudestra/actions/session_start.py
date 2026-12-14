"""`claudestra session start`: resume a session in claudestra's tmux, with Remote Control on.

Any session whose folder is known can be started. A staffer runs by its name on the staff, from the
folder its staff file gives; any other session by its title, from the folder it is filed under. Who
may start which is the relation's: a session off the staff is the user's alone.

A staffer with a rotation pending (`claudestra staff rotate`) is not resumed: its start carries the rotation out,
and the new session it begins takes the staffer's place. `session restart` and `claudestra autostart` start
through this action, so they do the same.
"""

from __future__ import annotations

from dataclasses import replace

from ..context import Context
from ..ops.common import Logged
from ..plan import Plan
from ..runners import Launch, StartResult, planned, sentence
from ..runners import tmux as runner
from ..schema import CLAUDE_DEFAULTS, LaunchSettings
from ..vocabulary import Relation
from .base import SessionAction
from .permissions import Relations
from .staff_rotate import Rotated, Rotation


def launch(session, settings: LaunchSettings = CLAUDE_DEFAULTS) -> Launch:
    """How to run the session: a staffer's from its staff file, any other's from where it is filed; resumed with
    the settings given, and its own where none is."""
    c = Context.current()
    resumed = c.staffer(session.id).launch if session.on_staff else session.launch
    return replace(resumed, settings=settings)


class Start(SessionAction):
    verb = "session start"
    who = Relations(
        frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED, Relation.LOGIN_AUTOSTART})
    )
    needs = ["pid-files", "proc-start", "slug-rule", "remote-control"]

    def __init__(self, session, settings: LaunchSettings = CLAUDE_DEFAULTS):
        super().__init__(session)
        self.settings = settings  # how it is resumed; a rotation begins its new session as it was logged
        self.rotation: Rotation | None = None  # the rotation it carries out, for a staffer with one pending

    def check(self) -> None:
        self._launch()  # refuses a session whose folder is not known
        st = self.context.staffer(self.session.id) if self.session.on_staff else None
        if st is None or st.staff_file.pending_rotation is None:
            self.rotation = None
            return
        self.rotation = self.rotation or Rotation(self, st)
        self.rotation.check()

    def plan(self) -> Plan:
        """The facts are what the start would run: the session resumed, or the new one its rotation begins."""
        c = self.context
        if self.rotation is not None:
            return self.rotation.plan()
        would = runner.plan_start(c.fs, c.machine.hostname, c.tmux, self._launch(), c.claude)
        return Plan((planned(would),), would)

    def _launch(self) -> Launch:
        return launch(self.session, self.settings)

    def apply(self, plan: Plan) -> StartResult | Rotated:
        if self.rotation is not None:
            return self.rotation.run(plan.facts)
        c = self.context
        return runner.start(c.fs, c.tmux, self._launch(), plan.facts)

    def logged(self, plan: Plan, result: StartResult | Rotated) -> Logged:
        if isinstance(result, Rotated):
            return Logged(
                result.session, f"rotated from {self.session.id}: {sentence(result.start)}", result.start.kind
            )
        return Logged(self.session.id, sentence(result), result.kind)
