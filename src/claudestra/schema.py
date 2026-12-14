"""The files claudestra keeps, as pydantic models of what is written in them: trust.yaml, a staff file, a manager's
open items and a trash entry's manifest (docs/architecture.md §6); preferences.yaml's is built in preferences.py.
config.py declares each kind of file with its model, and every read and write goes through that declaration. A
model's own serialisation is what is written of it: a field with nothing in it is left out.

A file is read entry by entry: `read` validates the whole, and where an entry fails, reports it, drops that entry
and validates the rest again, so one bad entry never costs the others. What a failure says is claudestra's own
wording for that part of the file, followed by the field that failed and pydantic's reason; where no wording is
given, pydantic's message alone.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    ValidationError,
    model_serializer,
    model_validator,
)

from .claude_fs import UUID
from .vocabulary import Effort, ItemState, Scope, Tag

SessionId = Annotated[str, StringConstraints(pattern=UUID.pattern)]
Tags = Annotated[list[Tag], Field(min_length=1)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


EMPTY = (None, "", [], {})


class Sparse(BaseModel):
    """A part of a file written with only the fields it has: one that is empty is left out."""

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {k: v for k, v in handler(self).items() if v not in EMPTY}


class _Strict(Sparse):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- trust.yaml ------------------------------------------------------------------------------------------------


class Permission(_Strict):
    """One rule's departures from its default: relations or kinds it is allowed to, or denied to."""

    allow: list[str] = []
    deny: list[str] = []


CASE = (
    ":"  # between a command and a case of it with a rule of its own, in the rule's name: `staff rotate:named-in-trust`
)


class CommandPermissions(Sparse):
    """What trust.yaml's `permissions` holds under a command: the departures of the command's own rule, and under
    its own name each case of the command that has a rule of its own, with that rule's."""

    model_config = ConfigDict(extra="allow", frozen=True)
    # How pydantic has a model say what its extra fields hold, which narrows the base class's own declaration.
    __pydantic_extra__: dict[str, Permission] = Field(init=False)  # pyright: ignore[reportIncompatibleVariableOverride]

    allow: list[str] = []
    deny: list[str] = []


def rules_of(permissions: dict[str, CommandPermissions]) -> dict[str, Permission]:
    """The section as one entry for each rule, by the rule's name: the command, or the command and the case."""
    found: dict[str, Permission] = {}
    for command, entry in permissions.items():
        if entry.allow or entry.deny:
            found[command] = Permission(allow=entry.allow, deny=entry.deny)
        for case, departures in (entry.model_extra or {}).items():
            found[f"{command}{CASE}{case}"] = departures
    return found


def permissions_of(rules: dict[str, Permission]) -> dict[str, CommandPermissions]:
    """The section as it is written, from one entry for each rule: a case under its command, a rule left at its
    default nowhere."""
    held: dict[str, dict[str, Any]] = {}
    for name, departures in rules.items():
        if not (departures.allow or departures.deny):
            continue
        command, _, case = name.partition(CASE)
        entry = held.setdefault(command, {})
        entry |= {case: departures} if case else {"allow": departures.allow, "deny": departures.deny}
    return {command: CommandPermissions(**entry) for command, entry in held.items()}


class Session(_Strict):
    """A session's entry: its scope, its own tags, or both. Its folders come from its staff file."""

    scope: Scope | None = None
    tags: Tags | None = None

    @model_validator(mode="after")
    def _something(self) -> Session:
        if self.scope is None and self.tags is None:
            raise ValueError("give its scope or its tags")
        return self


class TaggedFolder(_Strict):
    folder: str
    tags: Tags


class Machine(_Strict):
    """A machine: its home, its derived ID, an ssh address if it accepts connections, the staffers its login unit
    starts, and its tagged folders, written with ~ for its home."""

    home: str
    machine_id: str
    ssh: str | None = None
    autostart: list[SessionId] = []
    protected: list[TaggedFolder] = []


class Trust(_Strict):
    """trust.yaml in its current layout; an older one is brought to it first (layouts.py)."""

    sessions: dict[SessionId, Session] = {}
    machines: dict[str, Machine] = {}
    permissions: dict[str, CommandPermissions] = {}


TRUST_WORDING = {
    "sessions": "must be a session ID, with its scope (device or folder) or its tags; folders come from the session's "
    "staff file",
    "machines": "must have home and machine_id, ssh only if it accepts connections, autostart as a list of session "
    "IDs, and protected as a list of entries, each with a folder and its tags",
    "permissions": "must map each command to allow and deny, each a list of relations or kinds, and each case of it "
    "with a rule of its own to the same",
}


# --- a staff file ------------------------------------------------------------------------------------------------


AsText = Annotated[str, BeforeValidator(lambda v: "" if v is None else str(v))]  # a time YAML read as a datetime


class Rotation(Sparse):
    """A session a staffer had before: its ID, and when and why it was given up."""

    model_config = ConfigDict(frozen=True)
    session: SessionId
    rotated: AsText = ""
    reason: AsText = ""


def _given(v: Any) -> str | None:
    """A setting as written: nothing, or an empty one, is not given."""
    return (str(v).strip() or None) if v is not None else None


Setting = Annotated[str | None, BeforeValidator(_given)]


class LaunchSettings(BaseModel):
    """How a session claudestra begins is launched: each field is an option `claude` takes under the field's
    name, and one not given is left to claude's default. A command takes them, a pending rotation keeps them and
    a runner passes them on, all as this one value."""

    model_config = ConfigDict(frozen=True)
    model: Setting = None  # the model it runs on
    effort: Annotated[Effort | None, BeforeValidator(_given)] = None  # how hard it thinks

    def options(self) -> list[str]:
        """The options `claude` is given for them."""
        return [word for name, value in self if value for word in (f"--{name.replace('_', '-')}", value)]


CLAUDE_DEFAULTS = LaunchSettings()  # every setting left to claude


class PendingRotation(Sparse):
    """A rotation `staff rotate` logged, which the staffer's next start carries out: why, its brief, who logged it
    and when, the ID of the session it begins, chosen when it is logged so that every plan names the same one
    (a rotation logged before 0.6.3 has none, and its start chooses one), and how that session is launched. The
    launch settings are written beside the rest, each under its own name."""

    model_config = ConfigDict(frozen=True)
    reason: Text
    brief: AsText = ""
    by: AsText = ""
    logged: AsText = ""
    session: AsText = ""
    launch: LaunchSettings = CLAUDE_DEFAULTS

    @model_validator(mode="before")
    @classmethod
    def _gather(cls, raw: Any) -> Any:
        if not isinstance(raw, dict) or "launch" in raw:
            return raw
        settings = LaunchSettings.model_fields.keys() & raw.keys()
        return {k: v for k, v in raw.items() if k not in settings} | {"launch": {k: raw[k] for k in settings}}

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        out = handler(self)
        return {k: v for k, v in (out | out.pop("launch")).items() if v not in EMPTY}


class StaffEntry(BaseModel):
    """What a staff file says: the staffer's name, its folder on each machine, what it works on, the sessions it
    had before, and a rotation waiting for its next start. Its session is the file's name, and its autostart is
    trust.yaml's."""

    model_config = ConfigDict(frozen=True, populate_by_name=True)
    name: Text
    folders: dict[str, str] = Field(default={}, alias="folder")  # every machine's, as written, ~ for its home
    description: Text
    history: list[Rotation] = []  # the sessions it had before, oldest first
    pending_rotation: PendingRotation | None = None  # the rotation its next start carries out

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {k: v for k, v in handler(self).items() if v or k not in ("history", "pending_rotation")}


STAFF_WORDING = {
    "name": "name must be a non-empty string",
    "folder": "folder must map hostnames to paths",
    "description": "description must say what the staffer works on",
    "history": "history must be a list of the sessions it had, each with its session ID",
    "pending_rotation": "pending_rotation must give the reason for the rotation its next start carries out",
}
NOT_A_STAFFERS = {
    "session": "the session is the file name; drop the session key",
    "autostart": "autostart is not a staffer's to set; it is under each machine in trust.yaml",
}


# --- a manager's open items ----------------------------------------------------------------------------------------


class OpenItem(Sparse):
    """The summary of a piece of open work in a manager's project: a ULID, a title, a short description, its state,
    what it waits on (the user, upstream or a staffer's session ID), the specialist holding it, and where the
    project tracks it in detail."""

    model_config = ConfigDict(frozen=True)
    id: Text
    title: AsText = ""
    description: AsText = ""
    state: ItemState = ItemState.OPEN
    waiting_on: str | None = None
    held_by: str | None = None
    where: AsText = ""


class OpenItems(BaseModel):
    """A manager's open items, as its file lists them."""

    model_config = ConfigDict(frozen=True)
    items: list[OpenItem]


OPEN_ITEMS_WORDING = {"items": "is not a list of items under `items`; fix it by hand first"}


# --- a trash entry's manifest --------------------------------------------------------------------------------------


class Move(BaseModel):
    """One store moved into a trash entry: where it was, and where in the entry it is."""

    model_config = ConfigDict(frozen=True, populate_by_name=True)
    origin: str = Field(alias="from")
    to: str


class Manifest(BaseModel):
    """A trash entry's manifest, as portable.trash_into writes it: the session, where it was filed, its title,
    when it was trashed, every store moved, and what is known of why. It is written back, as it was read, less
    the moves a restore has put back."""

    model_config = ConfigDict(frozen=True, extra="allow")
    session_id: str = ""
    slug: str | None = None
    title: str | None = None
    removed_at: str | None = None
    moves: list[Move] = []
    reason: str | None = None
    moved_to: str | None = None  # the machine the session went on to
    moved_by: str | None = None  # the command that moved it on
    rotated_to: str | None = None  # the session that took a rotated staffer's place
    tags: list[str] = []  # the session's, when it was trashed

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        given = self.model_fields_set | (self.model_extra or {}).keys()
        return {k: v for k, v in handler(self).items() if k in given}


# --- reading -------------------------------------------------------------------------------------------------


def read[M: BaseModel](
    model: type[M],
    raw: dict,
    where: str,
    errors: list[str],
    wording: Mapping[str, str],
    entry: Callable[[tuple], tuple],
    unknown: str = "is not something this file holds",
    drops: bool = True,
) -> M | None:
    """`raw` as `model`. Each failure is reported in `errors` as `where: <entry>: <what>`, where `entry(loc)` is the
    part of the location that names the entry and `what` is the wording for its part of the file (in which
    `{given}` is what the file gives) followed by the field that failed and pydantic's reason for it, or, for a
    check the model makes itself, its own words. The entry a failure belongs to is dropped (`drop`) and the rest
    read again; a failure that cannot be isolated fails the whole file, which then reads as None, as any failure
    does where the file `drops` nothing."""
    raw = dict(raw)
    while True:
        try:
            return model.model_validate(raw)
        except ValidationError as e:
            isolated = True
            for err in e.errors():
                loc = tuple(err["loc"])
                named = entry(loc)
                if err["type"] == "value_error":
                    what = str(err.get("ctx", {}).get("error", err["msg"]))
                elif err["type"] == "extra_forbidden" and len(loc) == 1:
                    what = unknown
                elif (own := wording.get(str(loc[0]) if loc else "")) is None:
                    what = err["msg"]
                else:
                    field = ".".join(map(str, loc[max(1, len(named)) :]))
                    what = f"{own.format(given=err.get('input'))} ({field + ': ' if field else ''}{err['msg']})"
                line = ": ".join([where, *map(str, named), what])
                if line not in errors:
                    errors.append(line)
                isolated = drops and drop(raw, loc) and isolated
            if not isolated:
                return None


def in_section(loc: tuple) -> tuple:
    """The entry a failure names in a file of sections: the section and the key under it (trust.yaml)."""
    return loc[:2]


def drop(raw: dict, loc: tuple) -> bool:
    """Remove what a failure at `loc` belongs to: the entry of a section where it is under one (`sessions.<ID>`),
    else the top-level field (`history`, an unknown key). Whether there was anything to remove."""
    section = raw.get(loc[0]) if loc else None
    if len(loc) >= 2 and isinstance(section, dict) and loc[1] in section:
        raw[loc[0]] = {k: v for k, v in section.items() if k != loc[1]}
        return True
    if loc and loc[0] in raw:
        raw.pop(loc[0])
        return True
    return False
