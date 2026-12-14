"""`claudestra session compact`: compact a session, running or stopped.

Compaction needs the model, so a Claude Code process. A running session is asked to compact itself: through
claudestra's plugin where it is loaded there, which first has the session bring its open items and state
file up to date, and otherwise by typing `/compact` into it, which needs it running in claudestra's tmux. A
stopped session is resumed in claudestra's tmux from the folder it is filed under, exactly as `claudestra
session start` would, compacted the same way once it is idle (without the records turn, since its records
were brought up to date before it stopped), and stopped again once its transcript records the compaction.
Compacting a session only to start it pays to cache its context twice, so the plan says so.

It is authorized as one verb, and runs as a workflow of Start, waits, the request or Type, and Stop. A
running session is compacted without claudestra's lock, since the session may run claudestra itself while
it brings its records up to date.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..claude_fs import IDLE
from ..errors import Refused
from ..ops import compact as compact_ops
from ..ops.common import Logged
from ..plan import Plan, note
from ..runners import Exited, Running, Started, Unconfirmed, sentence
from ..vocabulary import Outcome, Relation
from .base import SessionAction, Workflow
from .permissions import Relations
from .session_start import Start, launch
from .session_stop import Ended, Stop
from .session_type import Type
from .session_wait import Wait

READY_WAIT = 120.0  # seconds for the resumed session to come up idle
ANSWER_WAIT = 30.0  # seconds for the plugin to take up a request before /compact is typed instead
STARTUP_WARNING = (
    "warning: this starts the session only to compact it, which pays to cache its context twice; "
    "compact a staffer as you stop it instead (`claudestra session stop --compact`)"
)


class Ask(SessionAction):
    """A step of Compact: ask the session's plugin to compact it, and wait for its answer. Where the plugin
    is not loaded in the session's run, or gives no answer in time (the request is then taken back),
    `fallback` types /compact instead, if there is one."""

    verb = "session compact"
    who = Relations(frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED}))
    needs = ["pid-files", "proc-start"]  # it finds the session's running process

    def __init__(self, session, instructions: str, records: bool, force: bool, fallback: Type | None):
        super().__init__(session)
        self.instructions, self.records, self.force, self.fallback = instructions, records, force, fallback

    def plan(self) -> Plan:
        first = "bring its open items and state file up to date, then " if self.records else ""
        typed = ", or type /compact into it" if self.fallback else ""
        return Plan.of([f"ask claudestra's plugin in {self.session.id[:8]} to {first}compact it{typed}"])

    def _type(self, why: str, say: bool = True) -> str | None:
        if self.fallback is None:
            raise Refused(why)
        self.fallback.check()
        self.fallback.apply(self.fallback.plan())
        return f"{why}; typed /compact into it" if say else None

    def apply(self, plan: Plan) -> str | None:
        sid, pid = self.session.id, self.session.running_pid
        if pid is None or not compact_ops.has_plugin(sid, pid):
            return self._type(f"claudestra's plugin is not loaded in {sid}", say=False)
        rid = compact_ops.ask(sid, self.instructions, self.records, self.force, self.subject.describe())
        got: dict = {}

        def answered() -> bool:
            got.update(compact_ops.answer(sid, rid) or {})
            return bool(got)

        try:
            Wait("the plugin to answer", answered, ANSWER_WAIT).run()
        except Refused:
            compact_ops.withdraw(sid)
            return self._type(f"claudestra's plugin in {sid} did not answer in {ANSWER_WAIT:g}s")
        compact_ops.withdraw(sid)
        if got.get("outcome") != "compacting":
            raise Refused(f"the plugin in {sid} did not compact it: {got.get('reason') or 'no reason given'}")
        return f"the plugin in {sid} is compacting it"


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

    @property
    def locks(self) -> bool:  # type: ignore[override]
        """A running session may run claudestra while it brings its records up to date."""
        return self.pid is None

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

    def workflow(self) -> Workflow:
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
                Ask(s, self.instructions, True, self.force, None)
                if compact_ops.has_plugin(s.id, self.pid)
                else self._typed()
            )
            return Workflow([step, *waits])
        return Workflow(
            [
                Start(s),
                Wait("the session to come up idle", idle, READY_WAIT),
                Ask(s, self.instructions, False, True, self._typed()),
                *waits,
            ],
            always=[Stop(s, force=True)],
        )

    def authorize(self) -> None:
        """Compact itself, and every step of its workflow, before the first runs."""
        super().authorize()
        self.workflow().authorize()

    def apply(self, plan: Plan) -> Compacted:
        results = self.workflow().run()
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
