"""`claudestra session compact`: compact a session, running or stopped.

Compaction needs the model, so a Claude Code process. A running session is asked to compact itself: through
claudestra's plugin where it is loaded there, which first has the session bring its open items and state
file up to date, and otherwise by typing `/compact` into it, which needs it running in claudestra's tmux. A
stopped session is resumed in claudestra's tmux from the folder it is filed under, exactly as `claudestra
session start` would, compacted the same way once it is idle (without the records turn, since its records
were brought up to date before it stopped), and stopped again once its transcript records the compaction.
Compacting a session only to start it pays to cache its context twice, so the plan says so.

It is authorized as one verb, and runs as steps: Start, waits, the request or Type, and Stop, each of which that
is an action authorized by its own rule before the first runs. Every wait lets claudestra's lock go, since the
session may run claudestra itself while it brings its records up to date.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..claude_fs import IDLE
from ..context import Context
from ..errors import Refused
from ..ops import compact as compact_ops
from ..ops.common import Logged, Undo, refuse_if_starting
from ..plan import Plan, note
from ..runners import Exited, Running, Started, Unconfirmed, sentence
from ..vocabulary import Outcome, Relation
from .base import SessionAction
from .permissions import Relations
from .session_start import Start, launch
from .session_stop import Ended, Stop
from .session_type import Type
from .steps import POLL, Part, Step, Steps, Wait

READY_WAIT = 120.0  # seconds for the resumed session to come up idle
ANSWER_WAIT = 30.0  # seconds for the plugin to take up a request before /compact is typed instead
STARTUP_WARNING = (
    "warning: this starts the session only to compact it, which pays to cache its context twice; "
    "compact a staffer as you stop it instead (`claudestra session stop --compact`)"
)


class Unanswered(Refused):
    """The session's plugin was asked, and gave no answer in time."""


class Ask(Step):
    """Ask the session's plugin to compact it, and wait for its answer. The request is taken back once it is
    answered, or when no answer comes in time."""

    waits = True

    def __init__(self, session, instructions: str, records: bool, force: bool):
        self.session, self.instructions, self.records, self.force = session, instructions, records, force

    @property
    def loaded(self) -> bool:
        """Whether the plugin is loaded in the session's run."""
        pid = self.session.running_pid
        return pid is not None and compact_ops.has_plugin(self.session.id, pid)

    def plan(self) -> Plan:
        first = "bring its open items and state file up to date, then " if self.records else ""
        return Plan.of([f"ask claudestra's plugin in {self.session.id[:8]} to {first}compact it"])

    def apply(self, plan: Plan, undo: Undo) -> str:
        c, sid = Context.current(), self.session.id
        if not self.loaded:
            raise Refused(f"claudestra's plugin is not loaded in {sid}")
        rid = compact_ops.ask(sid, self.instructions, self.records, self.force, c.subject.describe())
        got: dict = {}

        def answered() -> bool:
            got.update(compact_ops.answer(sid, rid) or {})
            return bool(got)

        answer = c.clock.wait_until(answered, ANSWER_WAIT, POLL)
        compact_ops.withdraw(sid)
        if not answer:
            raise Unanswered(f"claudestra's plugin in {sid} did not answer in {ANSWER_WAIT:g}s")
        if got.get("outcome") != "compacting":
            raise Refused(f"the plugin in {sid} did not compact it: {got.get('reason') or 'no reason given'}")
        return f"the plugin in {sid} is compacting it"


class AskElseType(Step):
    """Ask the session's plugin to compact it, and where it is not loaded in the session's run, or gives no
    answer in time, type /compact into the session instead, which is authorized as typing is."""

    waits = True

    def __init__(self, ask: Ask, typed: Type):
        self.ask, self.typed = ask, typed

    def authorize(self) -> None:
        self.typed.authorize()

    def plan(self) -> Plan:
        return Plan.of([f"{self.ask.plan().lines[0]}, or type /compact into it"])

    def _type(self) -> None:
        self.typed.check()
        self.typed.apply(self.typed.plan())

    def apply(self, plan: Plan, undo: Undo) -> str | None:
        if not self.ask.loaded:
            self._type()
            return None
        try:
            return self.ask.apply(self.ask.plan(), undo)
        except Unanswered as unanswered:
            self._type()
            return f"{unanswered}; typed /compact into it"


@dataclass(frozen=True)
class Compacted:
    """What a compaction did, step by step, and how the stop that followed it ended, for a session that was
    started only to be compacted."""

    lines: tuple[str, ...]
    stopped: Outcome | None = None


class Compact(SessionAction):
    verb = "session compact"
    who = Relations(frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED}))
    needs = ["pid-files", "proc-start", "slug-rule"]

    def __init__(
        self,
        session,
        instructions: str = "",
        timeout: float = 600.0,
        force: bool = False,
    ):
        super().__init__(session)
        self.instructions, self.timeout = instructions, timeout
        self.force = force
        self.pid = session.running_pid

    def check(self) -> None:
        r = self.session.record
        if r is None:
            raise Refused(f"{self.session.id} has no transcript on this machine")
        if self.session.transcript is None:  # filed under several slugs: which one a compaction is read from
            raise Refused(f"{self.session.id} has no single transcript on this machine")
        if (sf := self.context.trust.staff_file(self.session.id)) is not None and sf.pending_rotation:
            raise Refused(
                f"a rotation is pending for {sf.name!r}, so its conversation goes to the trash at its next start; "
                f"`claudestra staff rotate {sf.name} --cancel` drops the rotation"
            )
        self.pid = self.session.running_pid
        if self.pid is None:
            refuse_if_starting(self.session.id)
            launch(self.session)  # refuses one whose folder is not known
        elif not compact_ops.has_plugin(self.session.id, self.pid):
            self._typed().check()  # refuses one outside claudestra's tmux, or mid-turn

    def _typed(self) -> Type:
        return Type(self.session, f"/compact {self.instructions}".strip())

    def plan(self) -> Plan:
        """The facts are the process it runs as, where it runs, and whether its plugin is loaded there."""
        s = self.session
        if self.pid is None:
            return Plan.of(
                [
                    note(STARTUP_WARNING),
                    f"compact {s.id} ({s.name or '-'}): resume it in claudestra's tmux, compact it through its plugin "
                    "or by typing /compact, then stop it",
                ],
                (None, False),
            )
        if compact_ops.has_plugin(s.id, self.pid):
            return Plan.of(
                [f"compact {s.id} ({s.name or '-'}): ask its plugin to bring its records up to date, then compact it"],
                (self.pid, True),
            )
        return Plan.of([f"compact {s.id} ({s.name or '-'}): type {self._typed().text} into it"], (self.pid, False))

    def steps(self) -> Steps:
        """What compacting it takes, none of which is put back if a later one fails."""
        c, s = self.context, self.session
        transcript = s.transcript
        before = transcript.stat().st_size

        def compacted() -> bool:
            with transcript.open("rb") as fh:
                fh.seek(before)
                return compact_ops.BOUNDARY in fh.read()

        def idle() -> bool:
            return compact_ops.status(c.fs, s.id) == IDLE

        waits = [
            Wait("the compaction to be recorded", compacted, self.timeout),
            Wait("the session to settle after compacting", idle, self.timeout),
        ]
        if self.pid is not None:
            step = (
                Ask(s, self.instructions, True, self.force)
                if compact_ops.has_plugin(s.id, self.pid)
                else Part(self._typed())
            )
            return Steps([step, *waits], partial=True)
        return Steps(
            [
                Part(Start(s)),
                Wait("the session to come up idle", idle, READY_WAIT),
                AskElseType(Ask(s, self.instructions, False, True), self._typed()),
                *waits,
            ],
            always=[Part(Stop(s, force=True))],
            partial=True,
        )

    def authorize(self) -> None:
        """Compact itself, and every step of it that is an action, before the first runs."""
        super().authorize()
        self.steps().authorize()

    def apply(self, plan: Plan) -> Compacted:
        results = self.steps().run(Undo())
        out = [line for r in results for line in said(r)]
        out.insert(1 if self.pid is None else 0, f"compacted {self.session.id}")
        return Compacted(tuple(out), next((r.stop.kind for r in results if isinstance(r, Ended)), None))

    def logged(self, plan: Plan, result: Compacted) -> Logged:
        return Logged(self.session.id, "; ".join(result.lines), result.stopped)


def said(result: object) -> list[str]:
    """What a step of the compaction reports, as lines: nothing, for a wait or for text typed."""
    if isinstance(result, str):
        return result.splitlines()
    if isinstance(result, Ended):
        return result.lines
    return [sentence(result)] if isinstance(result, Running | Started | Exited | Unconfirmed) else []
