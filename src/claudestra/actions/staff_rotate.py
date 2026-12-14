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
from dataclasses import dataclass
from pathlib import Path

from .. import portable
from ..errors import Refused, Unchanged
from ..ops import open_items as items_ops
from ..ops import staff as staff_ops
from ..ops import trash as trash_ops
from ..ops import trust_file
from ..ops.common import Logged
from ..plan import Plan
from ..runners import Launch, StartPlan, StartResult, planned
from ..runners import tmux as runner
from ..schema import CLAUDE_DEFAULTS, LaunchSettings, PendingRotation
from ..trust import tilde
from ..vocabulary import Kind, Outcome, Relation, Tag
from .base import SessionAction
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
        self.trashing: trash_ops.Plan | None = None  # what its start trashes: the old session, where it is here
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
        self.trashing = trash_ops.plan(c.fs, c.trust, r, self.recent_minutes) if r is not None else None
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

    def plan(self) -> Plan:
        """The facts are the staffer's name, and the rotation logged, less who logs it and when, which are
        written as it is; none where the one pending is dropped."""
        sf = self.staffer.staff_file
        pending = sf.pending_rotation
        since = f" since {pending.logged or '?'}, by {pending.by or '?'} ({pending.reason})" if pending else ""
        if self.cancel:
            return Plan.of([f"drop the rotation pending for {sf.name!r}{since}"], (sf.name, None))
        old = (
            f"its old session {self.staffer.id} to the trash ({len(self.trashing.items)} stores)"
            if self.trashing
            else f"its old session {self.staffer.id} has no transcript here, so its conversation is gone"
        )
        launched = "".join(
            f", {how} {value}"
            for how, value in (("on", self.settings.model), ("at effort", self.settings.effort))
            if value
        )
        out = [
            f"log a rotation for {sf.name!r}, carried out at its next start: {old}, "
            f"a new session {self.new} begun with the brief" + launched
        ]
        if pending:
            out.append(f"it replaces the rotation pending{since}")
        entry = PendingRotation(
            reason=self.reason or "", brief=self.brief or "", session=self.new, launch=self.settings
        )
        return Plan.of(out, (sf.name, entry))

    def apply(self, plan: Plan) -> Pending:
        name, entry = plan.facts
        self.file = self.staffer.staff_file.file
        if entry is not None:
            entry = entry.model_copy(update={"by": self.subject.describe(), "logged": portable.now_local()})
        self.replaced = staff_ops.set_pending_rotation(self.file, entry)
        return Pending(name, entry is not None)

    def logged(self, plan: Plan, result: Pending) -> Logged:
        what = f"a rotation logged ({self.reason})" if result.pending else "the pending rotation dropped"
        return Logged(self.staffer.id, f"{result.name!r}: {what}")

    def undo(self) -> None:
        if self.file is not None:
            staff_ops.set_pending_rotation(self.file, self.replaced)
            self.file = None


@dataclass(frozen=True)
class Pending:
    """What `staff rotate` did: whether a rotation is pending for the staffer of this name once it has run."""

    name: str
    pending: bool


@dataclass(frozen=True)
class Rotated:
    """What a start that carried a rotation out did: how the new session's start ended, its ID, and whether the
    rotation was undone and is pending still, since the session never ran."""

    start: StartResult
    session: str
    undone: bool = False


class Rotation:
    """The rotation a staffer's next start carries out: a step of `session start` (actions/session_start.py),
    which runs it in place of resuming the staffer, under the start's own rule and lock. Not an action of its
    own, since who may rotate was settled when the rotation was logged."""

    def __init__(self, start, staffer):
        self.start, self.staffer = start, staffer
        self.new = self.pending.session or str(uuid.uuid4())  # chosen when it was logged
        self.trashing: trash_ops.Plan | None = None  # what goes to the trash: the old session, where it is here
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
        self.trashing = trash_ops.plan(c.fs, c.trust, r, 0) if r is not None else None

    @property
    def prompt(self) -> str:
        """The opening, written from the staff file, then the brief."""
        c, st = self.context, self.staffer
        sf = st.staff_file
        old = "is in claudestra's trash" if self.trashing else "Claude Code deleted, so it cannot be resumed"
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
        asked = {name: value for name, value in self.start.settings if value}  # at the start, which wins
        settings = self.pending.launch.model_copy(update=asked)
        return Launch(self.new, sf.name, sf.folder, new=True, prompt=self.prompt, settings=settings)

    def plan(self) -> Plan:
        """The facts are what starting the new session would run."""
        c, st = self.context, self.staffer
        sf = st.staff_file
        out = [f"carry out the rotation pending for {sf.name!r} ({self.pending.reason}), in place of resuming it"]
        if p := self.trashing:
            out.append(f"trash {st.id} ({p.session.name or '-'}): {len(p.items)} stores, {p.bytes / 1e6:.2f} MB")
        else:
            out.append(f"{st.id} has no transcript here: its conversation is gone")
        out.append(f"staff file of {sf.name!r}: {st.id}.yaml to {self.new}.yaml")
        if in_trust(c, st.id):
            out.append(f"trust.yaml: {st.id}'s scope, tags and autostart to {self.new}")
        would = runner.plan_start(c.fs, c.machine.hostname, c.tmux, self.launch, c.claude)
        return Plan.of([*out, planned(would)], would)

    def run(self, would: StartPlan) -> Rotated:
        c, st = self.context, self.staffer
        old = st.id
        reason = self.pending.reason
        rewrites_trust = in_trust(c, old)
        try:
            launch = self.launch  # its prompt is read from the staff file while it is still the old one's
            if self.trashing:
                self.entry = trash_ops.apply(c.fs, self.trashing, reason=f"rotated to {self.new}", rotated_to=self.new)
            self.rehomed = staff_ops.rehome(c.trust.config, old, self.new, portable.now_local(), reason)
            items_ops.follow(c.trust.config, old, self.new)
            self.items_moved = True
            c.refresh()
            if rewrites_trust:
                self.trust_before = trust_file.change(trust_file.rename_session(old, self.new))
                self.trust_changed = True
            result = runner.start(c.fs, c.tmux, launch, would)
        except Exception:
            self.undo()
            raise
        if result.kind is Outcome.EXITED:  # it never ran, so the staffer is put back as it was, its rotation pending
            self.undo()
            return Rotated(result, self.new, undone=True)
        return Rotated(result, self.new)

    def undo(self) -> None:
        """Put the staffer back on its old session, its rotation still pending: the new one stopped and trashed,
        trust.yaml and the staff file as they were, and the old session back from the trash."""
        c, old = self.context, self.staffer.id
        failed = []
        try:
            runner.stop(c.tmux, self.new, runner.plan_stop(c.fs, c.tmux, self.new, self.new[:8], force=True))
            c.refresh()
            if (r := c.model.sessions.get(self.new)) is not None:
                trash_ops.apply(c.fs, trash_ops.plan(c.fs, c.trust, r, 0), reason="a rotation undone")
        except Exception as e:  # noqa: BLE001 - the rest is put back regardless
            failed.append(f"the new session {self.new}: {e}")
        if self.trust_changed:
            trust_file.restore(self.trust_before)
            self.trust_changed = False
        if self.items_moved:
            items_ops.follow(c.trust.config, self.new, old)
            self.items_moved = False
        if self.rehomed is not None:
            staff_ops.unrehome(c.trust.config, old, self.new, self.rehomed)
            self.rehomed = None
        if self.entry is not None:
            trash_ops.restore(trash_ops.plan_restore(c.fs, self.entry.name))
            self.entry = None
        c.refresh()
        if failed:
            raise Refused(f"the staffer is back on {old}, its rotation still pending, but {'; '.join(failed)}")
