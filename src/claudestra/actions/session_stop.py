"""`claudestra session stop`: stop a session running in claudestra's tmux; its conversation is kept.

A running staffer is first given a turn of its own, through claudestra's plugin, in which it brings its records
(its open items, and its state file if it has one) up to date, and is stopped once that turn has ended, so that
whatever comes next, a resume or a rotation, finds them current. Compacted at its stop (`--compact`, or every stop
where the user's `compact-when` is `every-stop`), it is compacted through `session compact` instead, whose
compaction comes after the same records turn. A staffer in the middle of a turn is refused, since its records turn
could not start; `force` stops it at once, with neither. One whose plugin is missing, or older than the records turn
alone, is stopped with a note that its records were not brought up to date: the turn is there to keep records, not
to guard the stop. A session off the staff is stopped as it is. Given `recent_minutes`, as `session restart
--outdated` gives it, a session whose transcript was written that recently is refused, as one in use.

The records turn runs claudestra inside the staffer, so it is a step that waits with the lock let go, as the stop
itself is, which only waits for the session's process to end.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..claude_fs import IDLE
from ..context import Context
from ..errors import Refused
from ..ops import compact as compact_ops
from ..ops import preferences as prefs
from ..ops.common import Logged, Undo, refuse_if_recent
from ..plan import Plan, note
from ..runners import StopPlan, StopResult, planned, sentence
from ..runners import tmux as runner
from ..vocabulary import Relation
from .base import SessionAction
from .permissions import Relations
from .steps import POLL, Part, Step, Steps, Wait, wait_for

ANSWER_WAIT = 30.0  # seconds for the plugin to take up the request
SETTLE_WAIT = 30.0  # seconds for its status to read idle once the turn has ended


class RecordsTurn(Step):
    """Ask a running staffer's plugin for the turn in which it brings its records up to date, with no compaction
    after it, and wait until that turn has ended."""

    waits = True

    def __init__(self, session, timeout: float):
        self.session, self.timeout = session, timeout

    def plan(self) -> Plan:
        return Plan.of(
            [f"ask claudestra's plugin in {self.session.id[:8]} to have it bring its records up to date, and wait"]
        )

    def apply(self, plan: Plan, undo: Undo) -> str:
        c, sid = Context.current(), self.session.id
        rid = compact_ops.ask(sid, "", True, True, c.subject.describe(), compact=False)
        got: dict = {}

        def answered(*outcomes: str):
            def check() -> bool:
                got.clear()
                got.update(compact_ops.answer(sid, rid) or {})
                return got.get("outcome") in outcomes

            return check

        taken = c.clock.wait_until(answered("recording", "recorded", "skipped"), ANSWER_WAIT, POLL)
        compact_ops.withdraw(sid)
        if not taken:
            raise Refused(f"claudestra's plugin in {sid} did not answer in {ANSWER_WAIT:g}s")
        wait_for("the records turn to end", answered("recorded", "skipped"), self.timeout)
        if got.get("outcome") != "recorded":
            raise Refused(f"{sid} did not bring its records up to date: {got.get('reason') or 'no reason given'}")
        return f"{c.name_of(sid) or sid} brought its records up to date"


class Halting(Step):
    """Stop the session's window, as planned, waiting for its process to end. It writes no file, so it waits
    with the lock let go."""

    waits = True

    def __init__(self, session, would: StopPlan):
        self.session, self.would = session, would

    def plan(self) -> Plan:
        return Plan((planned(self.would),), self.would)

    def apply(self, plan: Plan, undo: Undo) -> StopResult:
        return runner.stop(Context.current().tmux, self.session.id, self.would)


@dataclass(frozen=True)
class Ended:
    """What a stop did: what came before it, step by step, and how the stop itself ended."""

    before: tuple[str, ...]
    stop: StopResult

    @property
    def lines(self) -> list[str]:
        return [*self.before, sentence(self.stop)]


class Stop(SessionAction):
    verb = "session stop"
    who = Relations(frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED}))
    needs = ["pid-files", "proc-start", "slug-rule"]

    def __init__(
        self,
        session,
        force: bool = False,
        compact: bool | None = None,
        timeout: float = 600.0,
        recent_minutes: float | None = None,
    ):
        super().__init__(session)
        self.force, self.timeout = force, timeout
        self.recent_minutes = recent_minutes  # given, a session written this recently is left alone, as in use
        self.compact = compact  # None: as the user's `compact-when` says
        self.first: str | None = None  # what comes before the stop: "records", "compact" or "unrecorded"

    def _compacting(self) -> bool:
        if self.compact is not None:
            return self.compact
        try:
            return prefs.load(self.context.trust.config).get("compact-when") == "every-stop"
        except Refused:
            return False

    def check(self) -> None:
        self.first = None
        s = self.session
        if self.recent_minutes is not None and s.here:
            refuse_if_recent(s.record, self.recent_minutes, "it may be in use; name it to restart it anyway")
        if self.force or not s.on_staff or (pid := s.running_pid) is None:
            return
        w = s.window
        if w is None or w.dead:
            return  # running outside claudestra's tmux, or exited: the stop itself says so
        if compact_ops.status(self.context.fs, s.id) != IDLE:
            raise Refused(
                f"{self.label!r} is in the middle of a turn; wait for it with `claudestra session wait {self.label}`, "
                "then stop it, or pass --force to stop it now without bringing its records up to date"
            )
        if self._compacting():
            self.first = "compact"
            self._compaction().check()
        else:
            self.first = "records" if compact_ops.records_alone(s.id, pid) else "unrecorded"

    def _compaction(self):
        from .session_compact import Compact  # it stops sessions itself, through this action

        return Compact(self.session, timeout=self.timeout)

    def _records(self) -> Steps:
        """The records turn, which leaves what it did in place where the session does not settle after it."""
        fs, sid = self.context.fs, self.session.id

        def idle() -> bool:
            return compact_ops.status(fs, sid) == IDLE

        return Steps(
            [
                RecordsTurn(self.session, self.timeout),
                Wait("the session to settle after its records turn", idle, SETTLE_WAIT),
            ],
            partial=True,
        )

    @property
    def unrecorded(self) -> str:
        return (
            f"claudestra's plugin in {self.label!r} is missing or older than "
            f"{compact_ops.RECORDS_ALONE}, so its records are not brought up to date first"
        )

    def authorize(self) -> None:
        super().authorize()
        if self.first == "compact":
            self._compaction().authorize()

    def plan(self) -> Plan:
        """The facts are what comes before the stop, its compaction's plan where it is compacted first, and what
        the stop would do to the session's window."""
        c = self.context
        compaction = self._compaction().plan() if self.first == "compact" else None
        before = {
            "compact": lambda: compaction.items,
            "records": lambda: self._records().plan(),
            "unrecorded": lambda: (note(f"note: {self.unrecorded}"),),
        }.get(self.first or "", tuple)()
        would = runner.plan_stop(c.fs, c.tmux, self.session.id, self.label, self.force)
        return Plan((*before, planned(would)), (self.first, compaction, would))

    def apply(self, plan: Plan) -> Ended:
        first, _, would = plan.facts
        undo = Undo()  # nothing a stop does is put back
        before: list[str] = []
        if first == "compact":
            (compacted,) = Steps([Part(self._compaction())]).run(undo)
            before += compacted.lines
        elif first == "records":
            before += [line for line in self._records().run(undo) if isinstance(line, str)]
        elif first == "unrecorded":
            before.append(f"not recorded  {self.unrecorded}")
        (stopped,) = Steps([Halting(self.session, would)]).run(undo)
        return Ended(tuple(before), stopped)

    def logged(self, plan: Plan, result: Ended) -> Logged:
        return Logged(self.session.id, "; ".join(result.lines), result.stop.kind)
