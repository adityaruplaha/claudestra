"""`claudestra session start`: resume a session in claudestra's tmux, with Remote Control on.

Any session whose folder is known can be started. A staffer runs by its name on the staff, from the
folder its staff file gives; any other session by its title, from the folder it is filed under. Who
may start which is the relation's: a session off the staff is the user's alone. The login unit starts
sessions only through `claudestra autostart`, whose starts are the case `session start (autostart)`.

A staffer with a rotation pending (`claudestra staff rotate`) is not resumed: its start carries the rotation out,
and the new session it begins takes the staffer's place. `session restart` and `claudestra autostart` start
through this action, so they do the same.
"""

from __future__ import annotations

import uuid
from dataclasses import replace

from ..context import Context
from ..errors import Refused
from ..ops import claude_version
from ..ops.common import Logged, Undo
from ..plan import Plan
from ..runners import Launch, Running, StartPlan, StartResult, planned, sentence
from ..runners import tmux as runner
from ..schema import CLAUDE_DEFAULTS, LaunchSettings
from ..session import Session, Staffer
from ..vocabulary import Case, Outcome, Relation
from .base import SessionAction
from .permissions import CaseRule, Relations
from .session_stop import Stop
from .staff_rotate import Rotated, TakingOver
from .steps import Step, Steps


def launch(session, settings: LaunchSettings = CLAUDE_DEFAULTS) -> Launch:
    """How to run the session: a staffer's from its staff file, any other's from where it is filed; resumed with
    the settings given, and its own where none is."""
    resumed = Staffer.find(session.id).launch if session.on_staff else session.launch
    return replace(resumed, settings=settings)


class Launching(Step):
    """Run a session in its window, as planned; one that runs already is left as it is."""

    def __init__(self, how: Launch, would: StartPlan):
        self.how, self.would = how, would

    def plan(self) -> Plan:
        return Plan((planned(self.would),), self.would)

    def apply(self, plan: Plan, undo: Undo) -> StartPlan:
        if not isinstance(self.would, Running):
            runner.launch(Context.current().tmux, self.how, self.would)
        return self.would


class ComingUp(Step):
    """Wait for a session just launched to come up, and say how it did; nothing to wait for, for one that ran
    already."""

    waits = True

    def __init__(self, how: Launch, would: StartPlan):
        self.how, self.would = how, would

    def plan(self) -> Plan:
        return Plan(())

    def apply(self, plan: Plan, undo: Undo) -> StartResult:
        if isinstance(self.would, Running):
            return self.would
        c = Context.current()
        return runner.started(c.fs, c.tmux, self.how)


def starting(how: Launch, would: StartPlan) -> list[Step]:
    """The steps of every start: the session run in its window, inside the lock, then the wait for it to come
    up, outside it. The last one's result is how the start ended."""
    return [Launching(how, would), ComingUp(how, would)]


STARTERS = frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED})


def started_by_autostart(action: Start) -> bool:
    return action.autostart


AUTOSTART = CaseRule(
    "session start",
    Case.AUTOSTART,
    about="by `claudestra autostart`, of a staffer it starts at login",
    rule=Relations(STARTERS | {Relation.LOGIN_AUTOSTART}),
    when=started_by_autostart,
)


class Start(SessionAction):
    verb = "session start"
    who = Relations(STARTERS)
    cases = (AUTOSTART,)
    needs = ["pid-files", "proc-start", "slug-rule", "remote-control"]

    def __init__(self, session, settings: LaunchSettings = CLAUDE_DEFAULTS, autostart: bool = False):
        super().__init__(session)
        self.settings = settings  # how it is resumed; a rotation begins its new session as it was logged
        self.autostart = autostart  # started by `claudestra autostart`, the one command the login unit runs  # how it is resumed; a rotation begins its new session as it was logged
        self.new = str(uuid.uuid4())  # the session a rotation begins, where none was chosen when it was logged

    def _rotating(self) -> TakingOver | None:
        """The step that carries out the rotation pending for it, where it is a staffer with one."""
        st = Staffer.find(self.session.id) if self.session.on_staff else None
        if st is None or st.staff_file.pending_rotation is None:
            return None
        return TakingOver(st, st.staff_file.pending_rotation.session or self.new, self.settings)

    def check(self) -> None:
        self._launch()  # refuses a session whose folder is not known
        if rotating := self._rotating():
            rotating.check()

    def _launch(self) -> Launch:
        return launch(self.session, self.settings)

    def plan(self) -> Plan:
        """The facts are how the session is run and what that would run: the session resumed, or the new one its
        rotation begins."""
        c = self.context
        rotating = self._rotating()
        how = rotating.launch if rotating else self._launch()
        would = runner.plan_start(c.fs, c.machine.hostname, c.tmux, how, c.claude)
        before = rotating.plan().items if rotating else ()
        return Plan((*before, planned(would)), (how, would))

    def apply(self, plan: Plan) -> StartResult | Rotated:
        how, would = plan.facts
        rotating = self._rotating()
        with Undo() as undo:
            *_, result = Steps([*([rotating] if rotating else []), *starting(how, would)]).run(undo)
            if rotating is None:
                return result
            if result.kind is not Outcome.EXITED:
                return Rotated(result, rotating.new)
            # It never ran, so the staffer is put back as it was, its rotation pending.
            if stuck := undo.unwind():
                raise Refused(
                    f"the staffer is back on {self.session.id}, its rotation still pending, but {'; '.join(stuck)}"
                )
            return Rotated(result, rotating.new, undone=True)

    def logged(self, plan: Plan, result: StartResult | Rotated) -> Logged:
        if isinstance(result, Rotated):
            return Logged(
                result.session, f"rotated from {self.session.id}: {sentence(result.start)}", result.start.kind
            )
        return Logged(self.session.id, sentence(result), result.kind)


def outdated_staffers(newest: str) -> list[Session]:
    """Every running staffer on a Claude Code older than `newest` that the subject may restart: stop, by
    `session stop`'s rule, and start again, by `session start`'s. Another's staffer is not found, rather than found
    and refused."""

    def may_restart(s: Session) -> bool:
        try:
            Stop(s).authorize()
            Start(s).authorize()
        except Refused:
            return False
        return True

    c = Context.current()
    return [
        s
        for r in c.model.sessions.values()
        if r.staff_file and claude_version.outdated(r.runs, newest)
        if may_restart(s := Session(r.session_id))
    ]
