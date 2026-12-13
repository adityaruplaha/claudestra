"""`claudestra staff rotate`: log a rotation, which gives a staffer a new session at its next start, keeping its
place on the staff.

A rotation is logged in the staffer's staff file, with its reason, its brief, who logged it and when, and nothing
else changes: the staffer keeps its session until its next `session start`, `session restart` or `claudestra
autostart`, which carries the rotation out (`Rotation`) instead of resuming it. That start trashes the old
session, if it has a transcript here, and begins the new one in the staffer's folder on this machine, which takes
over its staff file, name, description and every machine's folder, and in trust.yaml its scope and its place in
any machine's autostart. Who answers to it is worked out from folders, so a rotated manager's staffers answer to
the new session with nothing rewritten. `claudestra trash restore` finds the old session.

A running staffer is refused: its brief is written once it has stopped, so that it says how the work ended. So
is one running elsewhere, or whose conversation may live on another machine. Logging again replaces the
rotation pending, and `--cancel` drops it. The new session's first prompt is an opening written from the staff
file, then the brief; a session that logs a rotation gives the brief, since only it knows where the work stands.

Who may rotate is who may dismiss: the user, the staffer's manager, or the device scope where no manager holds
it. A staffer with a scope or one that starts at login is the user's, since its rotation rewrites trust.yaml, and
a device scope's over it where the user allows that in trust.yaml's `permissions` (`rotate a staffer in
trust.yaml`). That is settled when the rotation is logged; whoever starts the staffer carries it out under the
start's own rule.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from .. import portable
from ..errors import Refused, Unchanged
from ..ops import open_items as items_ops
from ..ops import staff as staff_ops
from ..ops import trash as trash_ops
from ..ops import trust_file
from ..ops.common import log
from ..runners import Launch, sentence
from ..schema import CLAUDE_DEFAULTS, LaunchSettings, PendingRotation
from ..trust import tilde
from ..vocabulary import Kind, Outcome, Relation, Tag
from .base import SessionAction, tmux
from .permissions import Relations, on_this_machine, require_user_if_tagged


def in_trust(context, sid: str) -> bool:
    """Whether trust.yaml names the session: a scope, tags, or a place in any machine's autostart."""
    t = context.trust
    return sid in t.scopes or sid in t.session_tags or any(sid in m.autostart for m in t.machines.values())


class Rotate(SessionAction):
    """On a staffer (claudestra.session.Staffer): log the rotation its next start carries out, or drop it."""

    verb = "staff rotate"
    who = Relations(frozenset({Relation.USER, Relation.MANAGER, Relation.D_UNMANAGED}))
    in_trust = Relations(
        frozenset({Relation.USER}),
        frozenset({Relation.D_MANAGER, Relation.D_UNMANAGED, Relation.D_MANAGED}),
        key="rotate a staffer in trust.yaml",
    )
    also = (in_trust,)
    needs = ["pid-files", "proc-start"]
    reversible = True

    def __init__(
        self,
        staffer,
        prompt: str | None = None,
        reason: str | None = None,
        recent_minutes: float = 10.0,
        cancel: bool = False,
        settings: LaunchSettings = CLAUDE_DEFAULTS,
    ):
        super().__init__(staffer)
        self.settings = settings
        self.reason = (reason or "").strip() or None
        self.brief = (prompt or "").strip() or None
        self.recent_minutes, self.cancel = recent_minutes, cancel
        self.new = str(uuid.uuid4())  # the session its start begins, named in every plan from now on
        self.plan: trash_ops.Plan | None = None
        self.file: Path | None = None  # the staff file written, once it is
        self.replaced: PendingRotation | None = None  # the rotation pending before, for an undo

    @property
    def staffer(self):
        return self.object

    def check(self) -> None:
        c, st = self.context, self.staffer
        sf = st.staff_file  # refuses one no longer on the staff
        if self.cancel:
            if sf.pending_rotation is None:
                raise Unchanged(f"no rotation is pending for {sf.name!r}")
            return
        host = c.machine.hostname
        if sf.folder is None:
            raise Refused(f"{sf.name!r} has no folder on {host}; rotate it on the machine it lives on")
        if not sf.folder.is_dir():
            raise Refused(f"{sf.name!r} works in {sf.folder}, which is not a folder")
        if (pid := st.running_pid) is not None:
            raise Refused(
                f"{sf.name!r} is running (pid {pid}); stop it first (`claudestra session stop {sf.name}`), "
                "then rotate it, so that its brief says how its work ended"
            )
        r = st.record
        if r is None and (others := [str(h) for h in sf.folders if str(h).lower() != host.lower()]):
            raise Refused(f"{sf.name!r} has no transcript here and may live on {', '.join(others)}; rotate it there")
        # Checked now, so the start that carries it out does not meet a refusal it could have been told of.
        self.plan = trash_ops.plan(c.fs, c.trust, r, self.recent_minutes) if r is not None else None
        if self.reason is None:
            raise Refused("say why it is rotated, for its history, with --reason")
        if self.brief is None and self.subject.kind != Kind.HUMAN:
            raise Refused("a session that rotates a staffer gives its brief, where the work stands; use --prompt")

    def authorize(self) -> None:
        if self.staffer.record is not None and not self.cancel:  # its old session goes to the trash
            require_user_if_tagged("rotating, which trashes the old session,", self, self.staffer, Tag.NO_TRASH)
        if not in_trust(self.context, self.staffer.id):
            super().authorize()
            return
        self.in_trust.require(self)  # its rotation rewrites trust.yaml: this rule alone says who may
        on_this_machine(self, self.staffer.id)

    def describe(self) -> list[str]:
        sf = self.staffer.staff_file
        pending = sf.pending_rotation
        since = f" since {pending.logged or '?'}, by {pending.by or '?'} ({pending.reason})" if pending else ""
        if self.cancel:
            return [f"drop the rotation pending for {sf.name!r}{since}"]
        old = (
            f"its old session {self.staffer.id} to the trash ({len(self.plan.items)} stores)"
            if self.plan
            else f"its old session {self.staffer.id} has no transcript here, so its conversation is gone"
        )
        out = [
            f"log a rotation for {sf.name!r}, carried out at its next start: {old}, "
            f"a new session {self.new} begun with the brief"
            + (f", on {self.settings.model}" if self.settings.model else "")
        ]
        if pending:
            out.append(f"it replaces the rotation pending{since}")
        return out

    def run(self) -> str:
        sf = self.staffer.staff_file
        self.file = sf.file
        entry = (
            None
            if self.cancel
            else PendingRotation(
                reason=self.reason or "",
                brief=self.brief or "",
                by=self.subject.describe(),
                logged=portable.now_local(),
                session=self.new,
                launch=self.settings,
            )
        )
        self.replaced = staff_ops.set_pending_rotation(sf.file, entry)
        if self.cancel:
            log(self.subject, "rotate", self.staffer.id, f"{sf.name!r}: the pending rotation dropped")
            return f"no rotation is pending for {sf.name!r} now"
        log(self.subject, "rotate", self.staffer.id, f"{sf.name!r}: a rotation logged ({self.reason})")
        return f"a rotation is pending for {sf.name!r}; its next start carries it out"

    def undo(self) -> None:
        if self.file is not None:
            staff_ops.set_pending_rotation(self.file, self.replaced)
            self.file = None


class Rotation:
    """The rotation a staffer's next start carries out: a step of `session start` (actions/session_start.py),
    which runs it in place of resuming the staffer, under the start's own rule and lock. Not an action of its
    own, since who may rotate was settled when the rotation was logged."""

    def __init__(self, start, staffer, claude: str, socket: str | None = None):
        self.start, self.staffer = start, staffer
        self.claude, self.socket = claude, socket
        self.new = self.pending.session or str(uuid.uuid4())  # chosen when it was logged
        self.plan: trash_ops.Plan | None = None
        self.entry = None  # the old session's trash entry, once trashed
        self.rehomed: str | None = None  # the staff file's text before, once moved
        self.items_moved = False
        self.trust_changed = False
        self.trust_before: str | None = None  # trust.yaml's text before it was changed; None where it had no file

    @property
    def context(self):
        return self.start.context

    @property
    def pending(self) -> PendingRotation:
        pending = self.staffer.staff_file.pending_rotation
        if pending is None:
            raise Refused(f"no rotation is pending for {self.staffer.staff_name!r}")
        return pending

    def check(self) -> None:
        """What a start checks before it carries the rotation out: a folder to begin the new session in, and an
        old session that can go to the trash. It was stopped when the rotation was logged, so it is not waited for."""
        c, st = self.context, self.staffer
        sf = st.staff_file
        if sf.folder is None or not sf.folder.is_dir():
            raise Refused(f"{sf.name!r} has no folder on {c.machine.hostname} to begin its new session in")
        r = st.record
        self.plan = trash_ops.plan(c.fs, c.trust, r, 0) if r is not None else None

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
        brief = self.pending.brief
        return opening + (f"\n\n{brief}" if brief else "")

    @property
    def launch(self) -> Launch:
        sf = self.staffer.staff_file
        return Launch(self.new, sf.name, sf.folder, new=True, prompt=self.prompt, settings=self.pending.launch)

    def describe(self) -> list[str]:
        from ..runners import tmux as runner

        c, st = self.context, self.staffer
        sf = st.staff_file
        out = [f"carry out the rotation pending for {sf.name!r} ({self.pending.reason}), in place of resuming it"]
        if p := self.plan:
            out.append(f"trash {st.id} ({p.session.name or '-'}): {len(p.items)} stores, {p.bytes / 1e6:.2f} MB")
        else:
            out.append(f"{st.id} has no transcript here: its conversation is gone")
        out.append(f"staff file of {sf.name!r}: {st.id}.yaml to {self.new}.yaml")
        if in_trust(c, st.id):
            out.append(f"trust.yaml: {st.id}'s scope, tags and autostart to {self.new}")
        would = runner.start(c.fs, c.machine.hostname, tmux(self.socket), self.launch, self.claude, dry=True)
        out.append(sentence(would))
        return out

    def run(self) -> str:
        from ..runners import tmux as runner

        c, st, subject = self.context, self.staffer, self.start.subject
        old, name = st.id, st.staff_name
        reason = self.pending.reason
        rewrites_trust = in_trust(c, old)
        try:
            launch = self.launch  # its prompt is read from the staff file while it is still the old one's
            if self.plan:
                self.entry = trash_ops.apply(
                    c.fs, subject, self.plan, reason=f"rotated to {self.new}", rotated_to=self.new
                )
            self.rehomed = staff_ops.rehome(c.trust.config, old, self.new, portable.now_local(), reason)
            items_ops.follow(c.trust.config, old, self.new)
            self.items_moved = True
            c.refresh()
            if rewrites_trust:
                self.trust_before = trust_file.change(c.trust.trust_file, self._renamer(old, self.new), c.name_of)
                self.trust_changed = True
            log(subject, "rotate", self.new, f"{name!r}, replacing {old}")
            result = runner.start(c.fs, c.machine.hostname, tmux(self.socket), launch, self.claude, dry=False)
        except Exception:
            self.undo()
            raise
        line = sentence(result)
        if result.kind is Outcome.EXITED:  # it never ran, so the staffer is put back as it was, its rotation pending
            self.undo()
            return f"{line}; the rotation is undone and still pending"
        log(subject, "spawn", self.new, line, result.kind)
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
        """Put the staffer back on its old session, its rotation still pending: the new one stopped and trashed,
        trust.yaml and the staff file as they were, and the old session back from the trash."""
        from ..runners import tmux as runner

        c, old = self.context, self.staffer.id
        failed = []
        try:
            runner.stop(c.fs, tmux(self.socket), self.new, self.new[:8], dry=False, force=True)
            c.refresh()
            if (r := c.model.sessions.get(self.new)) is not None:
                trash_ops.apply(
                    c.fs, self.start.subject, trash_ops.plan(c.fs, c.trust, r, 0), reason="a rotation undone"
                )
        except Exception as e:  # noqa: BLE001 - the rest is put back regardless
            failed.append(f"the new session {self.new}: {e}")
        if self.trust_changed:
            trust_file.restore(c.trust.trust_file, self.trust_before)
            self.trust_changed = False
        if self.items_moved:
            items_ops.follow(c.trust.config, self.new, old)
            self.items_moved = False
        if self.rehomed is not None:
            staff_ops.unrehome(c.trust.config, old, self.new, self.rehomed)
            self.rehomed = None
        if self.entry is not None:
            trash_ops.restore(c.fs, self.start.subject, self.entry.name, dry=False)
            self.entry = None
        c.refresh()
        if failed:
            raise Refused(f"the staffer is back on {old}, its rotation still pending, but {'; '.join(failed)}")
