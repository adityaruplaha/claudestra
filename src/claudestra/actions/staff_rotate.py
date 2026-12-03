"""`claudestra staff rotate`: give a staffer a new session, keeping its place on the staff.

Its main use is a staffer whose conversation is gone (`audit`'s staff report), which cannot be resumed. The
new session is begun in the staffer's folder on this machine and takes over its staff file, name,
description and every machine's folder, and in trust.yaml its scope and its place in any machine's autostart.
Who answers to it is worked out from folders, so a rotated manager's staffers answer to the new session with
nothing rewritten. The old session goes to the trash, where `claudestra trash restore` finds it.

A staffer running in claudestra's tmux and idle is stopped first, with no compaction, since its conversation
goes to the trash: its plugin has it bring its records up to date in a turn of its own, and it is stopped
once that turn ends, so the new session finds them current. One in the middle of a turn is refused, as is
one running elsewhere, or whose plugin is older than that turn. The stop and the rotation are separate
actions: the records turn runs claudestra itself, so the lock is taken only for the rotation, which checks
everything again, and a failure after the stop leaves the staffer stopped on its old session.

The new session's first prompt is an opening written from the staff file, then the brief given; a session
that rotates a staffer must give the brief, since only it knows where the work stands. Who may rotate is
who may dismiss: the user, the staffer's manager, or the device scope where no manager holds it. A staffer
with a scope or one that starts at login is the user's, since rotating it rewrites trust.yaml, and a device
scope's over it where the user allows that in trust.yaml's `permissions` (`rotate a staffer in trust.yaml`).
"""

from __future__ import annotations

import uuid

from .. import portable
from ..caller import Refused
from ..ops import compact as compact_ops
from ..ops import open_items as items_ops
from ..ops import staff as staff_ops
from ..ops import trash as trash_ops
from ..ops import trust_file
from ..ops.common import log
from ..runners import Launch
from ..trust import tilde
from .base import SessionAction, Workflow, tmux
from .permissions import (
    D_MANAGED,
    D_MANAGER,
    D_UNMANAGED,
    MANAGER,
    USER,
    Relations,
    on_this_machine,
    require_user_if_tagged,
)
from .session_stop import Stop
from .session_wait import Wait

ANSWER_WAIT = 30.0  # seconds for the plugin to take up the request
SETTLE_WAIT = 30.0  # seconds for its status to read idle once the turn has ended


class RecordsTurn(SessionAction):
    """A step of Rotate: ask a running staffer's plugin for the turn in which it brings its records up to
    date, with no compaction after it, and wait until that turn has ended."""

    verb = "staff rotate"
    who = Relations(frozenset({USER, MANAGER, D_UNMANAGED}))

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


class Rotate(SessionAction):
    """On a staffer (claudestra.session.Staffer)."""

    verb = "staff rotate"
    who = Relations(frozenset({USER, MANAGER, D_UNMANAGED}))
    in_trust = Relations(
        frozenset({USER}), frozenset({D_MANAGER, D_UNMANAGED, D_MANAGED}), key="rotate a staffer in trust.yaml"
    )
    also = (in_trust,)
    needs = ["pid-files", "proc-start", "remote-control"]
    reversible = True

    def __init__(
        self,
        staffer,
        claude: str,
        prompt: str | None = None,
        recent_minutes: float = 10.0,
        socket: str | None = None,
        reason: str | None = None,
        timeout: float = 600.0,
    ):
        super().__init__(staffer)
        self.new = str(uuid.uuid4())
        self.claude, self.socket, self.recent_minutes, self.timeout = claude, socket, recent_minutes, timeout
        self.prompt_given = prompt
        self.running = staffer.running_pid is not None  # then it is stopped first, outside the lock
        self.rotation: Rotate | None = None  # the rotation itself, once a running staffer is stopped
        self.reason = (reason or "").strip() or None
        self.brief = (prompt or "").strip() or None
        self.plan: trash_ops.Plan | None = None
        self.entry = None  # the old session's trash entry, once trashed
        self.rehomed: str | None = None  # the staff file's text before, once moved
        self.items_moved = False
        self.trust_before: str | None | bool = False  # False: trust.yaml not changed

    @property
    def staffer(self):
        return self.object

    @property
    def locks(self) -> bool:  # type: ignore[override]
        """A running staffer runs claudestra in its records turn, so the lock waits for the rotation itself."""
        return not self.running

    def _in_trust(self) -> bool:
        """Whether trust.yaml names the old session: a scope, tags, or a place in any machine's autostart."""
        t, sid = self.context.trust, self.staffer.id
        return sid in t.scopes or sid in t.session_tags or any(sid in m.autostart for m in t.machines.values())

    def check(self) -> None:
        c, st = self.context, self.staffer
        sf = st.staff_file  # refuses one no longer on the staff
        host = c.machine.hostname
        if sf.folder is None:
            raise Refused(f"{sf.name!r} has no folder on {host}; rotate it on the machine it lives on")
        if not sf.folder.is_dir():
            raise Refused(f"{sf.name!r} works in {sf.folder}, which is not a folder")
        pid = st.running_pid
        self.running = pid is not None
        if pid is not None:
            self._check_running(pid)
        r = st.record
        if r is None and (others := [str(h) for h in sf.folders if str(h).lower() != host.lower()]):
            raise Refused(f"{sf.name!r} has no transcript here and may live on {', '.join(others)}; rotate it there")
        # A running session's trash plan is made once it is stopped, by the rotation itself.
        self.plan = trash_ops.plan(c.fs, c.trust, r, self.recent_minutes) if r is not None and pid is None else None
        if self.reason is None:
            raise Refused("say why it is rotated, for its history, with --reason")
        if self.brief is None and self.subject.kind != "human":
            raise Refused("a session that rotates a staffer gives its brief, where the work stands; use --prompt")

    def _check_running(self, pid: int) -> None:
        """Refuse a running staffer that cannot be stopped for a rotation: one outside claudestra's tmux, one
        in the middle of a turn, or one whose plugin cannot give the records turn alone."""
        st = self.staffer
        name = st.staff_file.name
        w = st.window(self.socket)
        if w is None or w.dead:
            raise Refused(f"{name!r} is running outside claudestra's tmux (pid {pid}); stop it there first")
        if compact_ops.status(self.context.fs, st.id) != "idle":
            raise Refused(
                f"{name!r} is in the middle of a turn; wait for it with `claudestra session wait {name}`, then rotate it"
            )
        if not compact_ops.records_alone(st.id, pid):
            raise Refused(
                f"claudestra's plugin in {name!r} is missing or older than "
                f"{'.'.join(map(str, compact_ops.RECORDS_ALONE))}, so it cannot be asked to bring its records up "
                "to date; stop it first"
            )

    def stopping(self) -> Workflow:
        """For a running staffer: its records turn, then the stop."""
        st, fs = self.staffer, self.context.fs

        def idle() -> bool:
            return compact_ops.status(fs, st.id) == "idle"

        return Workflow(
            [
                RecordsTurn(st, self.timeout),
                Wait("the session to settle after its records turn", idle, SETTLE_WAIT),
                Stop(st, socket=self.socket),
            ]
        )

    def authorize(self) -> None:
        if self.running:
            self.stopping().authorize()
        if self.staffer.record is not None:  # its old session goes to the trash
            require_user_if_tagged("rotating, which trashes the old session,", self, self.staffer, "no-trash")
        if not self._in_trust():
            super().authorize()
            return
        self.in_trust.require(self)  # it rewrites trust.yaml: this rule alone says who may
        on_this_machine(self, self.staffer.id)

    @property
    def prompt(self) -> str:
        """The opening, written from the staff file, then the brief."""
        c, st = self.context, self.staffer
        sf = st.staff_file
        old = "is in claudestra's trash" if self.plan else "Claude Code deleted, so it cannot be resumed"
        scope = (
            f" You hold its {st.scope} scope; `claudestra staff list --tree` shows who answers to you."
            if st.scope
            else ""
        )
        opening = (
            f"You are {sf.name}, a staffer claudestra has rotated: you replace session {st.id}, whose conversation "
            f"{old}. Your staff file says you work on: {sf.description}. You work in {tilde(sf.folder, c.fs.home)} "
            f"and answer to {st.managed_by}.{scope} Load the claudestra:cli and claudestra:coordination skills; "
            "`claudestra whoami` says what you may do."
        )
        return opening + (f"\n\n{self.brief}" if self.brief else "")

    @property
    def launch(self) -> Launch:
        sf = self.staffer.staff_file
        return Launch(self.new, sf.name, sf.folder, new=True, prompt=self.prompt)

    def describe(self) -> list[str]:
        from ..runners import tmux as runner

        c, st = self.context, self.staffer
        sf = st.staff_file
        out = []
        if self.running:
            out += self.stopping().describe()
            out.append(f"once it is stopped, trash {st.id} ({st.name or '-'})")
        elif p := self.plan:
            out.append(f"trash {st.id} ({p.session.name or '-'}): {len(p.items)} stores, {p.bytes / 1e6:.2f} MB")
        else:
            out.append(f"{st.id} has no transcript here: its conversation is gone")
        out.append(f"staff file of {sf.name!r}: {st.id}.yaml to {self.new}.yaml")
        if self._in_trust():
            out.append(f"trust.yaml: {st.id}'s scope, tags and autostart to {self.new}")
        out.append(runner.start(c.fs, c.machine.hostname, tmux(self.socket), self.launch, self.claude, dry=True))
        return out

    def run(self) -> str:
        if self.running:
            return self._stop_then_rotate()
        return self._rotate()

    def _stop_then_rotate(self) -> str:
        """Stop the running staffer after its records turn, then rotate it as a stopped one, under the lock.
        It was stopped by claudestra a moment ago, so its trash plan does not wait for it to go quiet."""
        stopped = self.stopping().run()
        self.context.refresh()
        self.rotation = Rotate(
            self.context.staffer(self.staffer.id), self.claude, self.prompt_given, 0, self.socket, self.reason
        )
        done = self.rotation.perform()
        return "\n".join([*(line for line in stopped if isinstance(line, str)), done])

    def _rotate(self) -> str:
        from ..runners import tmux as runner

        c, st = self.context, self.staffer
        old, name = st.id, st.staff_name
        in_trust = self._in_trust()
        try:
            launch = self.launch  # its prompt is read from the staff file while it is still the old one's
            if self.plan:
                self.entry = trash_ops.apply(c.fs, self, self.plan, reason=f"rotated to {self.new}")
            self.rehomed = staff_ops.rehome(c.trust.config, old, self.new, portable.now_local(), self.reason)
            items_ops.follow(c.trust.config, old, self.new)
            self.items_moved = True
            c.refresh()
            if in_trust:
                self.trust_before = trust_file.change(c.trust.trust_file, self._renamer(old, self.new), c.name_of)
            log(self.subject, "rotate", self.new, f"{name!r}, replacing {old}")
            line = runner.start(c.fs, c.machine.hostname, tmux(self.socket), launch, self.claude, dry=False)
        except Exception:
            self.undo()
            raise
        if line.startswith("exited"):  # it never ran, so the staffer is put back as it was
            self.undo()
            return f"{line}; the rotate is undone"
        log(self.subject, "spawn", self.new, line)
        return f"{line}\nsession {self.new}"

    @staticmethod
    def _renamer(old: str, new: str):
        def edit(raw: dict) -> None:
            raw["sessions"] = {(new if k == old else k): v for k, v in raw["sessions"].items()}
            for m in raw["machines"].values():
                if m.get("autostart"):
                    m["autostart"] = [new if s == old else s for s in m["autostart"]]

        return edit

    def undo(self) -> None:
        """Put the staffer back on its old session: the new one stopped and trashed, trust.yaml and the staff
        file as they were, and the old session back from the trash. A staffer stopped for the rotation stays
        stopped."""
        from ..runners import tmux as runner

        if self.rotation is not None:
            self.rotation.undo()
            return

        c, old = self.context, self.staffer.id
        failed = []
        try:
            runner.stop(c.fs, tmux(self.socket), self.new, self.new[:8], dry=False, force=True)
            c.refresh()
            if (r := c.model.sessions.get(self.new)) is not None:
                trash_ops.apply(c.fs, self.subject, trash_ops.plan(c.fs, c.trust, r, 0), reason="a rotate undone")
        except Exception as e:  # noqa: BLE001 - the rest is put back regardless
            failed.append(f"the new session {self.new}: {e}")
        if self.trust_before is not False:
            trust_file.restore(c.trust.trust_file, self.trust_before)
            self.trust_before = False
        if self.items_moved:
            items_ops.follow(c.trust.config, self.new, old)
            self.items_moved = False
        if self.rehomed is not None:
            staff_ops.unrehome(c.trust.config, old, self.new, self.rehomed)
            self.rehomed = None
        if self.entry is not None:
            trash_ops.restore(c.fs, self, self.entry.name, dry=False)
            self.entry = None
        c.refresh()
        if failed:
            raise Refused(f"the staffer is back on {old}, but {'; '.join(failed)}")
