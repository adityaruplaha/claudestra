"""The closed vocabularies of claudestra, each an `enum.StrEnum` defined here and nowhere else.

A member's value is the word that is written to a file, put in JSON or typed at the command line, and a member
is written as that word wherever it goes: `json` writes a `str` subclass as its text, and PyYAML's safe dumper is
told the same here, once. Where a vocabulary is also spelled another way (in a sentence, or in trust.yaml's
`permissions` section), the member gives that spelling as a property. `RuleName` is the one word made of others:
a command and a case of it. This module imports nothing from the package.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import yaml

yaml.SafeDumper.add_multi_representer(StrEnum, lambda dumper, member: dumper.represent_str(member.value))


class Scope(StrEnum):
    """What a staffer manages, as trust.yaml's `sessions` section gives it (docs/design.md §3)."""

    DEVICE = "device"  # the machine: its top manager under the user
    FOLDER = "folder"  # a folder: the specialists working in it


class Kind(StrEnum):
    """What the caller is (docs/design.md §4): the user, a session by its scope, or claudestra's login unit."""

    HUMAN = "human"  # the user, at a terminal
    DEVICE = "device"  # a device-scope session
    FOLDER = "folder"  # a folder-scope session
    UNSCOPED = "unscoped"  # a session with no scope
    LOGIN = "login"  # claudestra's login unit

    @classmethod
    def of_scope(cls, scope: Scope | None) -> Kind:
        """The kind of a session with that scope."""
        return cls(scope.value) if scope is not None else cls.UNSCOPED

    @property
    def slug(self) -> str:
        """How trust.yaml's `permissions` section names it."""
        return _KIND_SLUGS[self]

    @property
    def meaning(self) -> str:
        """What it is, in a line, for whoever reads trust.yaml's `permissions` section."""
        return _KIND_MEANING[self]


_KIND_MEANING = {
    Kind.HUMAN: "the user, at a terminal with no Claude session in between",
    Kind.DEVICE: "a device scope: a machine's top manager",
    Kind.FOLDER: "a manager: a staffer with folder scope",
    Kind.UNSCOPED: "a session with no scope",
    Kind.LOGIN: "claudestra's login unit",
}

_KIND_SLUGS = {
    Kind.HUMAN: "user",
    Kind.DEVICE: "device",
    Kind.FOLDER: "manager",
    Kind.UNSCOPED: "specialist",
    Kind.LOGIN: "login",
}


class Relation(StrEnum):
    """The caller's relation to a session (docs/design.md §4). The value is how trust.yaml's `permissions` section
    names it; `prose` is how a sentence does."""

    USER = "user"  # the caller is the user, and nothing in the chain is Claude
    MANAGER = "manager"  # a folder scope, over a specialist it manages
    D_MANAGER = "device-over-manager"  # a device scope, over a folder-scope staffer
    D_UNMANAGED = "device-over-unmanaged"  # a device scope, over a specialist no manager holds
    D_MANAGED = "device-over-managed"  # a device scope, over a specialist under a manager
    D_DEVICE = "device-over-device"  # a device scope, over another device scope
    D_VISITOR = "device-over-visitor"  # a device scope, over a staffer that lives on another machine
    D_OTHER = "device-over-unstaffed"  # a device scope, over a session not on the staff
    LOGIN_AUTOSTART = "login-over-autostart"  # the login unit, over an autostart staffer
    SELF = "self"  # the session is the caller's own
    NONE = "none"

    @property
    def prose(self) -> str:
        """How a sentence names it."""
        return _RELATION_PROSE[self]

    @property
    def slug(self) -> str | None:
        """How trust.yaml's `permissions` section names it; None for the two it cannot name, since a session never
        acts on itself and no rule allows no relation."""
        return None if self in (Relation.SELF, Relation.NONE) else self.value

    @property
    def meaning(self) -> str:
        """What it is, in a line, for whoever reads trust.yaml's `permissions` section."""
        return _RELATION_MEANING[self]

    @classmethod
    def named(cls) -> list[Relation]:
        """The relations a rule can be written in, in the order they are listed."""
        return [r for r in cls if r.slug is not None]


_RELATION_MEANING = {
    Relation.USER: "the user, at a terminal with no Claude session in between",
    Relation.MANAGER: "a manager (folder scope), over a specialist in its folder",
    Relation.D_MANAGER: "a device scope, over a manager",
    Relation.D_UNMANAGED: "a device scope, over a specialist no manager holds",
    Relation.D_MANAGED: "a device scope, over a specialist under a manager",
    Relation.D_DEVICE: "a device scope, over another device scope",
    Relation.D_VISITOR: "a device scope, over a staffer that lives on another machine",
    Relation.D_OTHER: "a device scope, over a session not on the staff",
    Relation.LOGIN_AUTOSTART: "claudestra's login unit, over a staffer it starts at login",
    Relation.SELF: "a session, over itself",
    Relation.NONE: "none of these",
}

_RELATION_PROSE = {
    Relation.USER: "user",
    Relation.MANAGER: "manager",
    Relation.D_MANAGER: "device over a manager",
    Relation.D_UNMANAGED: "device over an unmanaged specialist",
    Relation.D_MANAGED: "device over a managed specialist",
    Relation.D_DEVICE: "device over a device scope",
    Relation.D_VISITOR: "device over a visitor",
    Relation.D_OTHER: "device over a session not on the staff",
    Relation.LOGIN_AUTOSTART: "the login unit, over an autostart staffer",
    Relation.SELF: "self",
    Relation.NONE: "none",
}


class Case(StrEnum):
    """A case of a command that has a rule of its own (docs/design.md §4): the value is how trust.yaml's
    `permissions` writes it under the command's `cases`, and how `--case` takes it."""

    AUTOSTART = "autostart"
    SCOPED_STAFFER = "scoped staffer"
    MOVED_COPIES = "moved copies"
    ROTATED_SESSIONS = "rotated sessions"
    OWN_FOLDER = "own folder"


@dataclass(frozen=True)
class RuleName:
    """What names a rule: a command, as it is typed, or a case of it with a rule of its own. A case is a `Case`
    where claudestra declares it, and whatever trust.yaml writes where it names one claudestra does not know."""

    command: str
    case: str | None = None

    def __str__(self) -> str:
        """The rule named in one string, in a refusal, the log, JSON and the questions: `trash purge (moved
        copies)`."""
        return f"{self.command} ({self.case})" if self.case else self.command

    @property
    def order(self) -> tuple[str, str]:
        """Where it is listed: by its command, the command's own rule before its cases."""
        return self.command, self.case or ""


class TagTarget(StrEnum):
    """What trust.yaml tags: a folder on a machine, or a session; the same words in `claudestra tags --json`."""

    FOLDER = "folder"
    SESSION = "session"


class Tag(StrEnum):
    """A tag on a folder or a session, and what it refuses (docs/design.md §5)."""

    MACHINE_BOUND = "machine-bound"
    FOLDER_BOUND = "folder-bound"
    NO_TRASH = "no-trash"
    NO_PURGE = "no-purge"

    @property
    def meaning(self) -> str:
        """What it refuses, in words."""
        return _TAG_MEANINGS[self]

    @property
    def leaves_machine(self) -> bool:
        """Whether it refuses a move to another machine."""
        return self in (Tag.MACHINE_BOUND, Tag.FOLDER_BOUND)


_TAG_MEANINGS = {
    Tag.MACHINE_BOUND: "never sent or fetched to another machine",
    Tag.FOLDER_BOUND: "never moved out of its folder, nor to another machine",
    Tag.NO_TRASH: "trashed only by the user",
    Tag.NO_PURGE: "its trash entry is deleted only when named",
}


class ItemState(StrEnum):
    """The state of an open item."""

    OPEN = "open"
    WAITING = "waiting"
    BLOCKED = "blocked"


class Awaited(StrEnum):
    """What an open item waits on, where that is not a staffer, which is written as its session's ID."""

    USER = "user"
    UPSTREAM = "upstream"


class Rest(StrEnum):
    """How a session `session wait` waited for came to rest."""

    IDLE = "idle"  # running, with its turn ended
    STOPPED = "stopped"  # not running


class Transfer(StrEnum):
    """The command that moved a session to another machine, as the trash entry it left behind records it."""

    SEND = "send"
    FETCH = "fetch"


class Outcome(StrEnum):
    """How an action's work ended: the ways a start or a stop ends, or would, and `failed` for any action that
    raised before it was done. The value is how claudestra's log writes it."""

    RUNNING = "running"
    WOULD_START = "would start"
    STARTED = "started"
    EXITED = "exited"
    UNCONFIRMED = "started, unconfirmed"
    NOT_HERE = "not here"
    WOULD_CLEAR = "would clear"
    CLEARED = "cleared"
    WOULD_STOP = "would stop"
    STOPPED = "stopped"
    FAILED = "failed"  # the action raised before it was done


class Reply(StrEnum):
    """What a session's plugin answers a request for a compaction or a records turn with (ops/compact.py)."""

    COMPACTING = "compacting"  # it compacts the session, after the records turn where one was asked for
    SKIPPED = "skipped"  # it does not, for the reason it gives
    RECORDING = "recording"  # the records turn alone has begun
    RECORDED = "recorded"  # and has ended


class Mark(StrEnum):
    """What a line of a plan says."""

    CHANGE = "change"  # something the action does
    SAME = "same"  # something that holds already, which it leaves as it is
    NOTE = "note"  # something to know before agreeing: a warning, or what is kept


class Effort(StrEnum):
    """How hard a session thinks, as `claude --effort` takes it."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"
