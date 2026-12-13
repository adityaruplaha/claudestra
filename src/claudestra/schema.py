"""The files claudestra keeps, as pydantic models of what is written in them: trust.yaml, the parts of a staff
file, and preferences.yaml (docs/architecture.md §6). trust.py and ops/preferences.py read the files through these
models; a staff file as a whole is `trust.StaffFile`, which also knows where it was read.

A file is read entry by entry: `read` validates the whole, and where an entry fails, reports it, drops that entry
and validates the rest again, so one bad entry never costs the others. What a failure says is claudestra's own
wording for that part of the file, followed by the field that failed and pydantic's reason; where no wording is
given, pydantic's message alone.
"""

from __future__ import annotations

from collections.abc import Callable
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
from .vocabulary import Scope, Tag

SessionId = Annotated[str, StringConstraints(pattern=UUID.pattern)]
Tags = Annotated[list[Tag], Field(min_length=1)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- trust.yaml ------------------------------------------------------------------------------------------------


class Permission(_Strict):
    """One action's departures from its default rule: relations or kinds it is allowed to, or denied to."""

    allow: list[str] = []
    deny: list[str] = []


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

    version: int
    sessions: dict[SessionId, Session] = {}
    machines: dict[str, Machine] = {}
    permissions: dict[str, Permission] = {}


TRUST_WORDING = {
    "version": "must be a whole number",
    "sessions": "must be a session ID, with its scope (device or folder) or its tags; folders come from the session's "
    "staff file",
    "machines": "must have home and machine_id, ssh only if it accepts connections, autostart as a list of session "
    "IDs, and protected as a list of entries, each with a folder and its tags",
    "permissions": "must map each action to allow and deny, each a list of relations or kinds",
}


# --- a staff file ------------------------------------------------------------------------------------------------


AsText = Annotated[str, BeforeValidator(lambda v: "" if v is None else str(v))]  # a time YAML read as a datetime


class Rotation(BaseModel):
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

    def options(self) -> list[str]:
        """The options `claude` is given for them."""
        return [word for name, value in self if value for word in (f"--{name.replace('_', '-')}", value)]


CLAUDE_DEFAULTS = LaunchSettings()  # every setting left to claude


class PendingRotation(BaseModel):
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
    def _spread(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        out = handler(self)
        return out | out.pop("launch")


def written(part: Rotation | PendingRotation) -> dict[str, Any]:
    """A part of a staff file as it is written: only the fields it has."""
    return {k: v for k, v in part.model_dump().items() if v}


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


# --- reading -------------------------------------------------------------------------------------------------


def read[M: BaseModel](
    model: type[M],
    raw: dict,
    where: str,
    errors: list[str],
    wording: dict[str, str],
    entry: Callable[[tuple], tuple],
    unknown: str = "is not something this file holds",
) -> M | None:
    """`raw` as `model`. Each failure is reported in `errors` as `where: <entry>: <what>`, where `entry(loc)` is the
    part of the location that names the entry and `what` is the wording for its part of the file (in which
    `{given}` is what the file gives) followed by the field that failed and pydantic's reason for it, or, for a
    check the model makes itself, its own words. The entry a failure belongs to is dropped (`drop`) and the rest
    read again; a failure that cannot be isolated fails the whole file, which then reads as None."""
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
                isolated = drop(raw, loc) and isolated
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
