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

The records turn runs claudestra inside the staffer, so a stop that gives one takes no lock.
"""

from __future__ import annotations

from ..claude_fs import IDLE
from ..errors import Refused
from ..ops import compact as compact_ops
from ..ops import preferences as prefs
from ..ops.common import log, refuse_if_recent
from ..runners import sentence
from ..vocabulary import Outcome, Relation
from .base import SessionAction, Workflow, tmux
from .permissions import Relations
from .session_wait import Wait

WHO = Relations(frozenset({Relation.USER, Relation.MANAGER, Relation.D_MANAGER, Relation.D_UNMANAGED}))
ANSWER_WAIT = 30.0  # seconds for the plugin to take up the request
SETTLE_WAIT = 30.0  # seconds for its status to read idle once the turn has ended


class RecordsTurn(SessionAction):
    """A step of Stop: ask a running staffer's plugin for the turn in which it brings its records up to date,
    with no compaction after it, and wait until that turn has ended."""

    verb = "session stop"
    who = WHO
    needs = ["pid-files", "proc-start"]  # it finds the session's running process

    def __init__(self, session, timeout: float):
        super().__init__(session)
        self.timeout = timeout

    def describe(self) -> list[str]:
        return [f"ask claudestra's plugin in {self.session.id[:8]} to have it bring its records up to date, and wait"]

    def run(self) -> str:
        sid = self.session.id
        rid = compact_ops.ask(sid, "", True, True, self.subject.describe(), compact=False)
        got: dict = {}

        def answered(*outcomes: str):
            def check() -> bool:
                got.clear()
                got.update(compact_ops.answer(sid, rid) or {})
                return got.get("outcome") in outcomes

            return check

        try:
            Wait("the plugin to take up the request", answered("recording", "recorded", "skipped"), ANSWER_WAIT).run()
        except Refused:
            compact_ops.withdraw(sid)
            raise Refused(f"claudestra's plugin in {sid} did not answer in {ANSWER_WAIT:g}s") from None
        compact_ops.withdraw(sid)
        Wait("the records turn to end", answered("recorded", "skipped"), self.timeout).run()
        if got.get("outcome") != "recorded":
            raise Refused(f"{sid} did not bring its records up to date: {got.get('reason') or 'no reason given'}")
        return f"{self.label} brought its records up to date"


class Stop(SessionAction):
    verb = "session stop"
    who = WHO
    needs = ["pid-files", "proc-start", "slug-rule"]

    def __init__(
        self,
        session,
        force: bool = False,
        socket: str | None = None,
        compact: bool | None = None,
        timeout: float = 600.0,
        recent_minutes: float | None = None,
    ):
        super().__init__(session)
        self.force, self.socket, self.timeout = force, socket, timeout
        self.recent_minutes = recent_minutes  # given, a session written this recently is left alone, as in use
        self.compact = compact  # None: as the user's `compact-when` says
        self.first: str | None = None  # what comes before the stop: "records", "compact" or "unrecorded"

    @property
    def locks(self) -> bool:  # type: ignore[override]
        """A staffer given a records turn runs claudestra in it, so its stop waits for no lock."""
        return self.first is None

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
        w = s.window(self.socket)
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

        return Compact(self.session, "", timeout=self.timeout, socket=self.socket)

    def _records(self) -> Workflow:
        fs, sid = self.context.fs, self.session.id

        def idle() -> bool:
            return compact_ops.status(fs, sid) == IDLE

        return Workflow(
            [
                RecordsTurn(self.session, self.timeout),
                Wait("the session to settle after its records turn", idle, SETTLE_WAIT),
            ]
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
        elif self.first == "records":
            self._records().authorize()

    def describe(self) -> list[str]:
        from ..runners import tmux as runner

        before = {
            "compact": lambda: self._compaction().describe(),
            "records": lambda: self._records().describe(),
            "unrecorded": lambda: [f"note: {self.unrecorded}"],
        }.get(self.first or "", list)()
        stop = runner.stop(self.context.fs, tmux(self.socket), self.session.id, self.label, dry=True, force=self.force)
        return [*before, sentence(stop)]

    def run(self) -> str:
        from ..runners import tmux as runner

        out: list[str] = []
        if self.first == "compact":
            out += [line for line in self._compaction().run() if isinstance(line, str)]
        elif self.first == "records":
            out += [line for line in self._records().run() if isinstance(line, str)]
        elif self.first == "unrecorded":
            out.append(f"not recorded  {self.unrecorded}")
        result = runner.stop(
            self.context.fs, tmux(self.socket), self.session.id, self.label, dry=False, force=self.force
        )
        line = sentence(result)
        if result.kind in (Outcome.STOPPED, Outcome.CLEARED):
            log(self.subject, "stop", self.session.id, line, result.kind)
        return "\n".join([*out, line])
