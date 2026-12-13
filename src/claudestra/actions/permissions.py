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

from ..caller import Caller, Refused, filed_under, transcript_problem
from ..context import Context
from ..portable import given_folder

# The subject's relation to a session.
USER = "user"  # the subject is the user, and nothing in the chain is Claude
SELF = "self"  # the session is the subject's own
MANAGER = "manager"  # a folder scope, over a specialist it manages
D_MANAGER = "device over a manager"  # a device scope, over a folder-scope staffer
D_UNMANAGED = "device over an unmanaged specialist"  # a device scope, over a specialist no manager holds
D_MANAGED = "device over a managed specialist"  # a device scope, over a specialist under a manager
D_DEVICE = "device over a device scope"  # a device scope, over another device scope
D_VISITOR = "device over a visitor"  # a device scope, over a staffer that lives on another machine
D_OTHER = "device over a session not on the staff"
LOGIN_AUTOSTART = "the login unit, over an autostart staffer"
NONE = "none"


def relation(subject: Caller, session) -> str:
    """The subject's relation to the session (a claudestra.session.Session)."""
    c = Context.current()
    if subject.kind == "human":
        return USER if not c.restricted else NONE
    if subject.session == session.id:
        return SELF
    if not session.on_staff:
        return D_OTHER if subject.kind == "device" else NONE
    st = c.staffer(session.id)
    sf, scope = st.staff_file, st.scope
    if subject.kind == "login":
        return LOGIN_AUTOSTART if st.autostart else NONE
    if subject.kind == "device":
        if not st.resident:  # a folder here does not put it under this machine's device scope
            return D_VISITOR
        if scope == "folder":
            return D_MANAGER
        if scope == "device":
            return D_DEVICE
        return D_MANAGED if st.managers else D_UNMANAGED
    # A folder scope's own specialists: those it manages, checked against the folder its process proves.
    if (
        subject.kind == "folder"
        and scope is None
        and subject.folder is not None
        and sf.folder is not None
        and any(m.id == subject.session for m in st.managers)
        and sf.folder.is_relative_to(subject.folder)
        and _filed_as_its_staff_file_says(c, sf)
    ):
        return MANAGER
    return NONE


def _filed_as_its_staff_file_says(c, sf) -> bool:
    """Whether the staffer is where its staff file puts it, so that the file's folder places it under a
    manager: filed there, or not yet filed anywhere, as a session just spawned is until Claude Code writes
    its transcript, when the file names a folder on this machine only, so that it lives nowhere else."""
    host = c.machine.hostname
    if not filed_under(c.fs, sf.session):
        return all(str(h).lower() == host.lower() for h in sf.folders)
    return not transcript_problem(c.fs, host, sf.session, sf.folder)


def relation_to_folder(subject: Caller, folder: Path, sid: str) -> str:
    """The subject's relation to a folder session `sid` would work in, for hiring it there: the relation
    it would have to the specialist hired."""
    folder = given_folder(folder)  # however it was reached, `..` never counts as inside
    c = Context.current()
    if subject.kind == "human":
        return USER if not c.restricted else NONE
    if subject.session == sid:
        return SELF
    managers = c.trust.managers_of(folder, c.model.sessions, sid)
    if subject.kind == "device":
        return D_MANAGED if managers else D_UNMANAGED
    if (
        subject.kind == "folder"
        and subject.folder is not None
        and folder.is_relative_to(subject.folder)
        and any(m.session == subject.session for m in managers)
    ):
        return MANAGER
    return NONE


def on_this_machine(action, sid: str | None = None, host: str | None = None) -> None:
    """A change to trust.yaml the user delegated is made by a session for its own machine only: for a staffer
    with a folder there, and to that machine's entry."""
    c = action.context
    if action.subject.kind == "human":
        return
    here = c.machine.hostname.lower()
    if host is not None and host.lower() != here:
        raise Refused(f"{action.verb} by a session is for its own machine, {c.machine.hostname}, not {host}")
    if sid is not None:
        sf = c.trust.staff_file(sid)
        if sf is None or not any(h.lower() == here for h in sf.folders):
            raise Refused(f"{action.verb} by a session is for staffers on its own machine, {c.machine.hostname}")


def require_on_session(verb: str, subject: Caller, session, allowed: frozenset[str], rel: str | None = None) -> None:
    """Refuse unless the subject's relation to the session (worked out here unless given) is one of
    `allowed`, saying why not."""
    rel = rel or relation(subject, session)
    if rel in allowed:
        return
    name = Context.current().name_of(session.id) or session.id
    if rel == SELF:
        raise Refused(f"a session may not run {verb} on itself")
    if rel == NONE and subject.kind == "human":
        raise Refused(f"{verb} needs the user at a terminal, and Claude is in the process chain (restricted mode)")
    may = ", ".join(sorted(allowed))
    raise Refused(
        f"{subject.describe()} may not run {verb} on {name!r}: its relation to it is {rel}; {verb} needs one of: {may}"
    )


def require_kind(verb: str, subject: Caller, kinds: frozenset[str]) -> None:
    """Refuse unless the subject's kind is one of `kinds`, and anything the user's alone in restricted mode."""
    if subject.kind not in kinds:
        who = (
            " or ".join(
                {"human": "the user at a terminal", "device": "a device-scope session"}.get(k, k) for k in sorted(kinds)
            )
            or "no one"
        )
        raise Refused(f"{verb} is for {who}; the caller is {subject.describe()}")
    if kinds == {"human"} and Context.current().restricted:
        raise Refused(f"{verb} is the user's alone, and Claude is in the process chain (restricted mode)")


def require_user_if_tagged(what: str, action, session, tag: str) -> None:
    """Refuse anyone but the user where the session carries `tag` (docs/design.md §5)."""
    if tag in session.tags:
        require_kind(f"{what} of a session tagged {tag}", action.subject, frozenset({"human"}))


def peers(subject: Caller, session) -> bool:
    """Whether the session is the subject's peer on the staff: for a specialist, another specialist with the same
    managers (none, for those the device scope runs); for a manager, another manager on its machine. Device
    scopes are each other's peers through D_DEVICE."""
    c = Context.current()
    if not session.on_staff or not subject.session or c.trust.staff_file(subject.session) is None:
        return False
    st, me = c.staffer(session.id), c.staffer(subject.session)
    if subject.kind == "unscoped" and st.scope is None:
        return {m.id for m in st.managers} == {m.id for m in me.managers} and st.staff_file.folder is not None
    return subject.kind == "folder" and st.scope == "folder" and st.staff_file.folder is not None


# Who may read a session's conversation, through `summary` and `peek`: the user, the session itself, whoever is
# above it in the chain of command, and its peers (docs/design.md §3).
READERS = frozenset({USER, SELF, MANAGER, D_MANAGER, D_UNMANAGED, D_MANAGED, D_DEVICE, D_OTHER})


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


RELATIONS = [USER, MANAGER, D_MANAGER, D_UNMANAGED, D_MANAGED, D_DEVICE, D_VISITOR, D_OTHER, LOGIN_AUTOSTART]

# How trust.yaml's `permissions` section names each relation, and each subject kind a Kinds rule names.
SLUGS = {
    USER: "user",
    MANAGER: "manager",
    D_MANAGER: "device-over-manager",
    D_UNMANAGED: "device-over-unmanaged",
    D_MANAGED: "device-over-managed",
    D_DEVICE: "device-over-device",
    D_VISITOR: "device-over-visitor",
    D_OTHER: "device-over-unstaffed",
    LOGIN_AUTOSTART: "login-over-autostart",
}
KIND_SLUGS = {"human": "user", "device": "device", "folder": "manager", "unscoped": "specialist", "login": "login"}
# What the config may add to a rule on a session, unless the rule says otherwise: any session's relation but
# the login unit's, which only ever starts staffers at login.
SESSION_GRANTABLE = frozenset({MANAGER, D_MANAGER, D_UNMANAGED, D_MANAGED, D_DEVICE, D_VISITOR, D_OTHER})


def overrides(verb: str) -> tuple[frozenset[str], frozenset[str]]:
    """What trust.yaml's `permissions` adds to the verb's rule and takes from it, as slugs."""
    o = Context.current().trust.permissions.get(verb, {})
    return frozenset(o.get("allow", ())), frozenset(o.get("deny", ()))


def configured(verb: str, default: frozenset[str], grantable: frozenset[str], slugs: dict[str, str]) -> frozenset[str]:
    """The relations (or kinds) a verb allows: its default, with what the config adds from `grantable`, less
    what it takes away, the user never among those taken."""
    allow, deny = overrides(verb)
    added = {r for r in grantable if slugs[r] in allow}
    taken = {r for r in default | added if slugs.get(r) in deny and slugs.get(r) != "user"}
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

    allowed: frozenset[str]
    grantable: frozenset[str] = SESSION_GRANTABLE
    key: str | None = None

    def effective(self, verb: str) -> frozenset[str]:
        return configured(self.key or verb, self.allowed, self.grantable, SLUGS)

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

    kinds: frozenset[str]
    grantable: frozenset[str] = frozenset()
    key: str | None = None

    def effective(self, verb: str) -> frozenset[str]:
        return configured(self.key or verb, self.kinds, self.grantable, KIND_SLUGS)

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
    if isinstance(rule, Relations):
        return {SLUGS[r] for r in rule.grantable}, {SLUGS[r] for r in rule.allowed | rule.grantable if r in SLUGS} - {
            "user"
        }
    if isinstance(rule, Kinds):
        return {KIND_SLUGS[k] for k in rule.grantable}, {KIND_SLUGS[k] for k in rule.kinds | rule.grantable} - {"user"}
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
                    + ("; the user is never denied anything" if slug == "user" else "")
                )
    return out
