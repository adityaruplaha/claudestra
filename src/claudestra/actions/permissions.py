"""How permission is worked out (docs/design.md §4, docs/architecture.md §6.1). Each action declares who may take it, in its own file: its
`who`, one rule: `Relations` (the subject's relations to the session it acts on), `ToFolder` (for
hiring), `Kinds` (the subject kinds, for an action on anything else) or `Anyone`. This module says what
the relations are, works one out (`relation`, from the same code that says who a staffer answers to,
`Trust.managers_over`), and refuses with the reason. Whatever is the user's alone is refused in restricted mode,
whoever the subject is taken to be, since a Claude session may be driving the terminal. `matrix()`
collects every action's rule, for `claudestra permissions list`.

A rule is the default. The user may change it in trust.yaml's `permissions` section (docs/design.md §4), which holds only
what differs from the defaults: relations or kinds a verb allows besides its default, and ones it does not.
Each rule says what may be added to it (`grantable`); the user is never taken away, a session never acts on
itself, and nothing grants what restricted mode refuses.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..caller import Caller, filed_under, transcript_problem
from ..context import Context
from ..errors import Refused
from ..portable import given_folder
from ..vocabulary import Kind, Relation, Scope, Tag


def relation(subject: Caller, session) -> Relation:
    """The subject's relation to the session (a claudestra.session.Session)."""
    c = Context.current()
    if subject.kind == Kind.HUMAN:
        return Relation.USER if not c.restricted else Relation.NONE
    if subject.session == session.id:
        return Relation.SELF
    if not session.on_staff:
        return Relation.D_OTHER if subject.kind == Kind.DEVICE else Relation.NONE
    st = c.staffer(session.id)
    sf, scope = st.staff_file, st.scope
    if subject.kind == Kind.LOGIN:
        return Relation.LOGIN_AUTOSTART if st.autostart else Relation.NONE
    if subject.kind == Kind.DEVICE:
        if not st.resident:  # a folder here does not put it under this machine's device scope
            return Relation.D_VISITOR
        if scope == Scope.FOLDER:
            return Relation.D_MANAGER
        if scope == Scope.DEVICE:
            return Relation.D_DEVICE
        return Relation.D_MANAGED if st.managers else Relation.D_UNMANAGED
    # A folder scope's own specialists: those it manages, checked against the folder its process proves.
    if (
        subject.kind == Kind.FOLDER
        and scope is None
        and subject.folder is not None
        and sf.folder is not None
        and any(m.id == subject.session for m in st.managers)
        and sf.folder.is_relative_to(subject.folder)
        and _filed_as_its_staff_file_says(c, sf)
    ):
        return Relation.MANAGER
    return Relation.NONE


def _filed_as_its_staff_file_says(c, sf) -> bool:
    """Whether the staffer is where its staff file puts it, so that the file's folder places it under a
    manager: filed there, or not yet filed anywhere, as a session just spawned is until Claude Code writes
    its transcript, when the file names a folder on this machine only, so that it lives nowhere else."""
    host = c.machine.hostname
    if not filed_under(c.fs, sf.session):
        return all(str(h).lower() == host.lower() for h in sf.folders)
    return not transcript_problem(c.fs, host, sf.session, sf.folder)


def relation_to_folder(subject: Caller, folder: Path, sid: str) -> Relation:
    """The subject's relation to a folder session `sid` would work in, for hiring it there: the relation
    it would have to the specialist hired."""
    folder = given_folder(folder)  # however it was reached, `..` never counts as inside
    c = Context.current()
    if subject.kind == Kind.HUMAN:
        return Relation.USER if not c.restricted else Relation.NONE
    if subject.session == sid:
        return Relation.SELF
    managers = c.trust.managers_of(folder, c.model.sessions, sid)
    if subject.kind == Kind.DEVICE:
        return Relation.D_MANAGED if managers else Relation.D_UNMANAGED
    if (
        subject.kind == Kind.FOLDER
        and subject.folder is not None
        and folder.is_relative_to(subject.folder)
        and any(m.session == subject.session for m in managers)
    ):
        return Relation.MANAGER
    return Relation.NONE


def on_this_machine(action, sid: str | None = None, host: str | None = None) -> None:
    """A change to trust.yaml the user delegated is made by a session for its own machine only: for a staffer
    with a folder there, and to that machine's entry."""
    c = action.context
    if action.subject.kind == Kind.HUMAN:
        return
    here = c.machine.hostname.lower()
    if host is not None and host.lower() != here:
        raise Refused(f"{action.verb} by a session is for its own machine, {c.machine.hostname}, not {host}")
    if sid is not None:
        sf = c.trust.staff_file(sid)
        if sf is None or not any(h.lower() == here for h in sf.folders):
            raise Refused(f"{action.verb} by a session is for staffers on its own machine, {c.machine.hostname}")


def require_on_session(
    verb: str, subject: Caller, session, allowed: frozenset[Relation], rel: Relation | None = None
) -> None:
    """Refuse unless the subject's relation to the session (worked out here unless given) is one of
    `allowed`, saying why not."""
    rel = rel or relation(subject, session)
    if rel in allowed:
        return
    name = Context.current().name_of(session.id) or session.id
    if rel == Relation.SELF:
        raise Refused(f"a session may not run {verb} on itself")
    if rel == Relation.NONE and subject.kind == Kind.HUMAN:
        raise Refused(f"{verb} needs the user at a terminal, and Claude is in the process chain (restricted mode)")
    may = ", ".join(sorted(r.prose for r in allowed))
    raise Refused(
        f"{subject.describe()} may not run {verb} on {name!r}: its relation to it is {rel.prose}; "
        f"{verb} needs one of: {may}"
    )


def require_kind(verb: str, subject: Caller, kinds: frozenset[Kind]) -> None:
    """Refuse unless the subject's kind is one of `kinds`, and anything the user's alone in restricted mode."""
    if subject.kind not in kinds:
        who = (
            " or ".join(
                {Kind.HUMAN: "the user at a terminal", Kind.DEVICE: "a device-scope session"}.get(k, k)
                for k in sorted(kinds)
            )
            or "no one"
        )
        raise Refused(f"{verb} is for {who}; the caller is {subject.describe()}")
    if kinds == {Kind.HUMAN} and Context.current().restricted:
        raise Refused(f"{verb} is the user's alone, and Claude is in the process chain (restricted mode)")


def require_user_if_tagged(what: str, action, session, tag: Tag) -> None:
    """Refuse anyone but the user where the session carries `tag` (docs/design.md §5)."""
    if tag in session.tags:
        require_kind(f"{what} of a session tagged {tag}", action.subject, frozenset({Kind.HUMAN}))


def peers(subject: Caller, session) -> bool:
    """Whether the session is the subject's peer on the staff: for a specialist, another specialist with the same
    managers (none, for those the device scope runs); for a manager, another manager on its machine. Device
    scopes are each other's peers through Relation.D_DEVICE."""
    c = Context.current()
    if not session.on_staff or not subject.session or c.trust.staff_file(subject.session) is None:
        return False
    st, me = c.staffer(session.id), c.staffer(subject.session)
    if subject.kind == Kind.UNSCOPED and st.scope is None:
        return {m.id for m in st.managers} == {m.id for m in me.managers} and st.staff_file.folder is not None
    return subject.kind == Kind.FOLDER and st.scope == Scope.FOLDER and st.staff_file.folder is not None


# Who may read a session's conversation, through `summary` and `peek`: the user, the session itself, whoever is
# above it in the chain of command, and its peers (docs/design.md §3).
READERS = frozenset(
    {
        Relation.USER,
        Relation.SELF,
        Relation.MANAGER,
        Relation.D_MANAGER,
        Relation.D_UNMANAGED,
        Relation.D_MANAGED,
        Relation.D_DEVICE,
        Relation.D_OTHER,
    }
)


def require_may_read(what: str, action, session) -> None:
    """Refuse a read of the session's conversation to anyone not above it in the chain of command or its peer."""
    subject = action.subject
    if relation(subject, session) in READERS or peers(subject, session):
        return
    name = Context.current().name_of(session.id) or session.id
    raise Refused(
        f"{subject.describe()} may not read {what} of {name!r}: that is for the user, whoever is above it in "
        "the chain of command, and its peers"
    )


# What the config may add to a rule on a session, unless the rule says otherwise: any session's relation but
# the login unit's, which only ever starts staffers at login.
SESSION_GRANTABLE = frozenset(Relation.named()) - {Relation.USER, Relation.LOGIN_AUTOSTART}


def overrides(verb: str) -> tuple[frozenset[str], frozenset[str]]:
    """What trust.yaml's `permissions` adds to the verb's rule and takes from it, as slugs."""
    o = Context.current().trust.permissions.get(verb, {})
    return frozenset(o.get("allow", ())), frozenset(o.get("deny", ()))


def configured[V: (Relation, Kind)](verb: str, default: frozenset[V], grantable: frozenset[V]) -> frozenset[V]:
    """The relations (or kinds) a verb allows: its default, with what the config adds from `grantable`, less
    what it takes away, the user never among those taken."""
    allow, deny = overrides(verb)
    added = {r for r in grantable if r.slug in allow}
    taken = {r for r in default | added if r.slug in deny and r.slug != Relation.USER.slug}
    return frozenset((default | added) - taken)


# --- the rules an action declares, as its `who` ----------------------------------------------------


class Rule(Protocol):
    def require(self, action) -> None:
        """Refuse, saying why, unless the action's subject may take it."""


def _session(obj):
    """The session an action acts on: its object, or the session its object names (a session ID)."""
    return obj if hasattr(obj, "on_staff") else Context.current().session(obj)


@dataclass(frozen=True)
class Relations:
    """An action on a session: the subject's relations to it that may take it, and those the config may add.
    `key` names the rule in the config where it is not the action's verb (a rule an action applies besides
    its own, such as rotating a staffer that trust.yaml names)."""

    allowed: frozenset[Relation]
    grantable: frozenset[Relation] = SESSION_GRANTABLE
    key: str | None = None

    def effective(self, verb: str) -> frozenset[Relation]:
        return configured(self.key or verb, self.allowed, self.grantable)

    def require(self, action) -> None:
        verb = self.key or action.verb
        require_on_session(verb, action.subject, _session(action.object), self.effective(verb))


@dataclass(frozen=True)
class ToFolder(Relations):
    """Hiring: the relation the subject would have to the specialist hired, worked out from the folder it
    will work in (`action.folder_here`), since the session is not on the staff yet. Restoring from the trash
    uses it too, with the folder the session worked in."""

    def require(self, action) -> None:
        verb = self.key or action.verb
        rel = relation_to_folder(action.subject, action.folder_here, _session(action.object).id)
        require_on_session(verb, action.subject, _session(action.object), self.effective(verb), rel)


@dataclass(frozen=True)
class Kinds:
    """An action on anything else: the subject kinds that may take it, and those the config may add; the
    user's alone is refused in restricted mode."""

    kinds: frozenset[Kind]
    grantable: frozenset[Kind] = frozenset()
    key: str | None = None

    def effective(self, verb: str) -> frozenset[Kind]:
        return configured(self.key or verb, self.kinds, self.grantable)

    def require(self, action) -> None:
        verb = self.key or action.verb
        require_kind(verb, action.subject, self.effective(verb))


@dataclass(frozen=True)
class Anyone:
    """No refusal of its own: a reading action, or one whose parts are each authorized as their own verb."""

    note: str = "anyone"

    def require(self, action) -> None:
        return None


def matrix() -> dict[str, Rule]:
    """Every action that changes something, by verb, with the rule it declares, and every rule an action
    applies besides its own (its `also`), by the rule's key."""
    from . import base, load_all

    load_all()
    found: dict[str, Rule] = {}

    def walk(cls):
        for sub in cls.__subclasses__():
            if (
                "verb" in sub.__dict__
                and sub.changes
                and sub.__module__.startswith("claudestra.actions.")
                and sub is not base.Transaction
            ):
                found[sub.verb] = sub.who
                for rule in sub.__dict__.get("also", ()):
                    found[rule.key] = rule
            walk(sub)

    walk(base.Action)
    return dict(sorted(found.items()))


def grantable_slugs(rule: Rule) -> tuple[set[str], set[str]]:
    """(what the config may add to a rule, what it may take from it), as slugs."""
    user = Relation.USER.slug
    if isinstance(rule, Relations):
        named = {r.slug for r in rule.allowed | rule.grantable if r.slug is not None}
        return {r.slug for r in rule.grantable if r.slug is not None}, named - {user}
    if isinstance(rule, Kinds):
        return {k.slug for k in rule.grantable}, {k.slug for k in rule.kinds | rule.grantable} - {user}
    return set(), set()


def permission_problems(permissions: dict[str, dict[str, list[str]]]) -> list[str]:
    """What in trust.yaml's `permissions` claudestra cannot apply: an action it does not know, a relation the
    rule cannot be given or have taken, and the user taken from anything. Such an entry is ignored."""
    rules = matrix()
    out = []
    for verb, entry in permissions.items():
        rule = rules.get(verb)
        if rule is None:
            out.append(f"trust.yaml: permissions: {verb}: no such action; `claudestra permissions list` lists them")
            continue
        may_add, may_take = grantable_slugs(rule)
        for slug in entry.get("allow", []):
            if slug not in may_add:
                out.append(
                    f"trust.yaml: permissions: {verb}: {slug} cannot be allowed it; it can be given "
                    + (", ".join(sorted(may_add)) or "nothing")
                )
        for slug in entry.get("deny", []):
            if slug not in may_take:
                out.append(
                    f"trust.yaml: permissions: {verb}: {slug} cannot be denied it"
                    + ("; the user is never denied anything" if slug == Relation.USER.slug else "")
                )
    return out
