"""`claudestra staff rotate`: log a rotation, which gives a staffer a new session at its next start, keeping its
place on the staff.

A rotation is logged in the staffer's staff file, with its reason, its brief, who logged it and when, and nothing
else changes: the staffer keeps its session until its next `session start`, `session restart` or `claudestra
autostart`, which carries the rotation out (`TakingOver`, a step of that start) instead of resuming it. That start trashes the old
session, if it has a transcript here, and begins the new one in the staffer's folder on this machine, which takes
over its staff file, name, description and every machine's folder, and in trust.yaml its scope and its place in
any machine's autostart. Who answers to it is worked out from folders, so a rotated manager's staffers answer to
the new session with nothing rewritten. `claudestra trash restore` finds the old session.

A running staffer is refused: its brief is written once it has stopped, so that it says how the work ended. So
is one running elsewhere, or whose conversation may live on another machine. Logging again replaces the
rotation pending, and `--cancel` drops it (`CancelRotation`). The new session's first prompt is an opening written from the staff
file, then the brief; a session that logs a rotation gives the brief, since only it knows where the work stands.

Who may rotate is who may dismiss: the user, the staffer's manager, or the device scope where no manager holds
it. A staffer with a scope is the user's, and a device scope's over it where the user allows that in trust.yaml's
`permissions` (`staff rotate (scoped staffer)`). A rotation that rewrites trust.yaml (a staffer with a scope, tags of
its own or autostart) is made by a session for its own machine only. That is settled when the rotation is logged;
whoever starts the staffer carries it out under the start's own rule.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from functools import cached_property

from .. import portable
from ..context import Context
from ..errors import Refused, Unchanged
from ..ops import open_items as items_ops
from ..ops import staff as staff_ops
from ..ops import trash as trash_ops
from ..ops import trust_file
from ..ops.common import Logged, Undo, refuse_if_starting
from ..plan import Plan
from ..runners import Launch, StartResult
from ..runners import tmux as runner
from ..schema import CLAUDE_DEFAULTS, LaunchSettings, PendingRotation
from ..session import Staffer
from ..trust import tilde
from ..vocabulary import Case, Kind, Relation, Tag
from .base import SessionAction
from .permissions import CaseRule, Relations, described, on_this_machine, require_user_if_tagged
from .steps import Step


def rewrites_trust(sid: str) -> bool:
    """Whether a rotation of the session rewrites trust.yaml, which names it: by a scope, by tags of its own, or by a
    place in any machine's autostart."""
    t = Context.current().trust
    return sid in t.scopes or sid in t.session_tags or any(sid in m.autostart for m in t.machines.values())


def its_staffer_has_a_scope(action: Rotate | CancelRotation) -> bool:
    """Whether the staffer the action is on holds a scope, which makes its rotation the user's unless delegated."""
    return action.staffer.id in Context.current().trust.scopes


WHO = Relations(frozenset({Relation.USER, Relation.MANAGER, Relation.D_UNMANAGED}))
CASES = (
    CaseRule(
        "staff rotate",
        Case.SCOPED_STAFFER,
        about="a staffer with a scope",
        rule=Relations(
            frozenset({Relation.USER}),
            frozenset({Relation.D_MANAGER, Relation.D_UNMANAGED, Relation.D_MANAGED}),
        ),
        when=its_staffer_has_a_scope,
    ),
)


def pending_since(pending: PendingRotation | None) -> str:
    """When a pending rotation was logged, by whom and why, as the end of a plan's line; nothing for none."""
    return f" since {pending.logged or '?'}, by {pending.by or '?'} ({pending.reason})" if pending else ""


class Rotate(SessionAction):
    """On a staffer (claudestra.session.Staffer): log the rotation its next start carries out."""

    verb = "staff rotate"
    who = WHO
    cases = CASES
    needs = ["pid-files", "proc-start"]

    def __init__(
        self,
        staffer: Staffer,
        prompt: str | None = None,
        reason: str | None = None,
        recent_minutes: float = 10.0,
        settings: LaunchSettings = CLAUDE_DEFAULTS,
    ):
        super().__init__(staffer)
        self.settings = settings
        self.reason = (reason or "").strip() or None
        self.brief = (prompt or "").strip() or None
        self.recent_minutes = recent_minutes
        self.new = str(uuid.uuid4())  # the session its start begins, named in every plan from now on
        self.trashing: trash_ops.Plan | None = None  # what its start trashes: the old session, where it is here

    @property
    def staffer(self) -> Staffer:
        return self.object

    def check(self) -> None:
        c, st = self.context, self.staffer
        sf = st.staff_file  # refuses one no longer on the staff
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
        refuse_if_starting(st.id)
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
        if self.staffer.record is not None:  # its old session goes to the trash
            require_user_if_tagged("rotating, which trashes the old session,", self, self.staffer, Tag.NO_TRASH)
        super().authorize()
        if rewrites_trust(self.staffer.id):  # trust.yaml is rewritten, which a session does for its own machine
            on_this_machine(self, self.staffer.id)

    def plan(self) -> Plan:
        """The facts are the staffer's name, and the rotation logged, less who logs it and when, which are
        written as it is."""
        sf = self.staffer.staff_file
        pending = sf.pending_rotation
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
            out.append(f"it replaces the rotation pending{pending_since(pending)}")
        entry = PendingRotation(
            reason=self.reason or "", brief=self.brief or "", session=self.new, launch=self.settings
        )
        return Plan.of(out, (sf.name, entry))

    def apply(self, plan: Plan) -> Pending:
        name, entry = plan.facts
        entry = entry.model_copy(update={"by": self.subject.describe(), "logged": portable.now_local()})
        staff_ops.set_pending_rotation(self.staffer.staff_file.file, entry)
        return Pending(name, True)

    def logged(self, plan: Plan, result: Pending) -> Logged:
        return Logged(self.staffer.id, f"{result.name!r}: a rotation logged ({self.reason})")


class CancelRotation(SessionAction):
    """On a staffer: drop the rotation pending for it, so that its next start resumes it. Whoever may log a
    rotation for it may drop one."""

    verb = Rotate.verb
    who = WHO
    cases = CASES
    needs = ["pid-files", "proc-start"]

    @property
    def staffer(self) -> Staffer:
        return self.object

    def check(self) -> None:
        sf = self.staffer.staff_file  # refuses one no longer on the staff
        if sf.pending_rotation is None:
            raise Unchanged(f"no rotation is pending for {sf.name!r}")

    def authorize(self) -> None:
        super().authorize()
        if rewrites_trust(self.staffer.id):
            on_this_machine(self, self.staffer.id)

    def plan(self) -> Plan:
        """The facts are the staffer's name."""
        sf = self.staffer.staff_file
        return Plan.of([f"drop the rotation pending for {sf.name!r}{pending_since(sf.pending_rotation)}"], sf.name)

    def apply(self, plan: Plan) -> Pending:
        staff_ops.set_pending_rotation(self.staffer.staff_file.file, None)
        return Pending(plan.facts, False)

    def logged(self, plan: Plan, result: Pending) -> Logged:
        return Logged(self.staffer.id, f"{result.name!r}: the pending rotation dropped")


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


class TakingOver(Step):
    """A step of the start that carries a rotation out (actions/session_start.py), under that start's own rule,
    since who may rotate was settled when the rotation was logged: the old session to the trash, and the staff
    file, the staffer's open items and its place in trust.yaml to the new session, which the start then begins
    in place of resuming the old one. Each is pushed onto the start's undo stack as it is done, so that a start
    that fails, or whose session never runs, leaves the staffer on its old session with its rotation pending."""

    def __init__(self, staffer: Staffer, new: str, asked: LaunchSettings):
        self.staffer, self.new, self.asked = staffer, new, asked  # `new`: the session the start begins

    @property
    def pending(self) -> PendingRotation:
        pending = self.staffer.staff_file.pending_rotation
        if pending is None:
            raise Refused(f"no rotation is pending for {self.staffer.staff_name!r}")
        return pending

    @cached_property
    def trashing(self) -> trash_ops.Plan | None:
        """What goes to the trash: the old session, where it is here. It was stopped when the rotation was
        logged, so it is not waited for."""
        c = Context.current()
        r = self.staffer.record
        return trash_ops.plan(c.fs, c.trust, r, 0) if r is not None else None

    def check(self) -> None:
        """A folder to begin the new session in, and an old session that can go to the trash."""
        sf = self.staffer.staff_file
        if sf.folder is None or not sf.folder.is_dir():
            host = Context.current().machine.hostname
            raise Refused(f"{sf.name!r} has no folder on {host} to begin its new session in")
        _ = self.trashing

    @property
    def prompt(self) -> str:
        """The opening, written from the staff file, then the brief."""
        c, st = Context.current(), self.staffer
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
        """How the new session is begun: as the rotation was logged, but for what the start itself asks."""
        asked = {name: value for name, value in self.asked if value}  # at the start, which wins
        settings = self.pending.launch.model_copy(update=asked)
        return replace(self.staffer.launch, session=self.new, new=True, prompt=self.prompt, settings=settings)

    def plan(self) -> Plan:
        st = self.staffer
        sf = st.staff_file
        out = [f"carry out the rotation pending for {sf.name!r} ({self.pending.reason}), in place of resuming it"]
        if p := self.trashing:
            out.append(f"trash {st.id} ({p.session.name or '-'}): {len(p.items)} stores, {p.bytes / 1e6:.2f} MB")
        else:
            out.append(f"{st.id} has no transcript here: its conversation is gone")
        out.append(f"staff file of {sf.name!r}: {st.id}.yaml to {self.new}.yaml")
        if rewrites_trust(st.id):
            out.append(f"trust.yaml: {st.id}'s scope, tags and autostart to {self.new}")
        return Plan.of(out)

    def apply(self, plan: Plan, undo: Undo) -> None:
        c = Context.current()
        config, old, new, reason = c.trust.config, self.staffer.id, self.new, self.pending.reason
        named = rewrites_trust(old)
        if trashing := self.trashing:
            entry = trash_ops.apply(c.fs, trashing, reason=f"rotated to {new}", rotated_to=new)
            undo.push(f"the old session {old}", lambda: trash_ops.restore(trash_ops.plan_restore(c.fs, entry.name)))
        before = staff_ops.rehome(config, old, new, portable.now_local(), reason)
        undo.push("its staff file", lambda: staff_ops.unrehome(config, old, new, before))
        items_ops.follow(config, old, new)
        undo.push("its open items", lambda: items_ops.follow(config, new, old))
        c.refresh()
        if named:
            trust = trust_file.change(trust_file.rename_session(old, new), described)
            undo.push("trust.yaml", lambda: trust_file.restore(trust))
        # Pushed before the new session is begun, so that it is the first thing put back if it is.
        undo.push(f"the new session {new}", lambda: gone(new))


def gone(sid: str) -> None:
    """Stop a session a rotation began, and trash what it wrote, for a rotation that is undone."""
    c = Context.current()
    runner.stop(c.tmux, sid, runner.plan_stop(c.fs, c.tmux, sid, sid[:8], force=True))
    c.refresh()
    if (r := c.model.sessions.get(sid)) is not None:
        trash_ops.apply(c.fs, trash_ops.plan(c.fs, c.trust, r, 0), reason="a rotation undone")
