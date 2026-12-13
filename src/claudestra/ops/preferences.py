"""The user's preferences (docs/architecture.md §6.6): `preferences.yaml` in the config folder, kept in step between
machines with the rest of it. `claudestra setup` asks each one; sessions read them with `claudestra
preferences`, since the config folder is closed to them. "ask" leaves the choice to the user each time.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, create_model

from .. import schema
from ..caller import Refused
from ..portable import atomic_write_text
from . import migrate

FILE = "preferences.yaml"


VERSION = migrate.PREFERENCES.version  # preferences.yaml's layout (ops/migrate.py)


@dataclass(frozen=True)
class Choice:
    """A preference answered by one of a few words, each with what it means."""

    question: str
    choices: dict[str, str]  # value -> what it means, for the question and for sessions reading it
    unset: str = "ask the user"  # what holds until the user chooses

    @property
    def annotation(self):
        return Literal[tuple(self.choices)]

    def means(self, value) -> str:
        return self.choices[value] if value is not None else f"not chosen, so {self.unset}"

    @property
    def takes(self) -> str:
        return f"is one of {', '.join(self.choices)}"


@dataclass(frozen=True)
class Text:
    """A preference answered in the user's own words, which sessions read as the user's."""

    question: str
    max_length: int = 500
    multiline: bool = False
    unset: str = "nothing"

    @property
    def annotation(self):
        return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=self.max_length)]

    def means(self, value) -> str:
        return value if value is not None else f"not chosen, so {self.unset}"

    @property
    def takes(self) -> str:
        return f"is {'' if self.multiline else 'one line of '}text, up to {self.max_length} characters"


Preference = Choice | Text

PREFERENCES: dict[str, Preference] = {
    "finished-transcripts": Choice(
        "Once a session's work has gone out (a report handed in, a change merged), what happens to its conversation?",
        {
            "ask": "ask the user whether to keep it",
            "keep": "keep it; propose removing a session only when the user asks",
            "disposable": "it has served its purpose: offer to trash it without raising the loss of its history",
        },
    ),
    "fan-out-model": Choice(
        "When a session runs many subagents on one job, which model do they use?",
        {
            "ask": "project the usage and ask the user before launching anything large",
            "same": "the session's own model, whatever the size",
            "cheaper": "a cheaper model for a heavy fan-out, the session's own for a light one; "
            "say the projection and the choice before launching anything large",
        },
    ),
    "device-scopes-machine-bound": Choice(
        "Is a device-scope session bound to its own machine?",
        {
            "yes": "never move it to another machine, or give it a folder on one; claudestra refuses",
            "no": "allow it, with a warning",
        },
        unset="yes",
    ),
    "update-reminders": Choice(
        "Should claudestra remind you, at your terminal, when a newer release is out?",
        {"yes": "check at most once a day, and say so when a newer release is out", "no": "never check"},
        unset="yes",
    ),
    "when-away": Choice(
        "While you are away, what does a session do when it meets a decision that is yours?",
        {
            "wait": "stop and wait for the user",
            "continue": "hold only what depends on the user, write the decision down where the user will look, and "
            "carry on with the rest; contain anything that goes wrong with steps that can be undone",
        },
    ),
    "state-files": Text(
        "Who keeps a state file besides the open items, to carry what matters past a context window: in what form, "
        "where, and how each is named?",
        max_length=1000,
        unset="no one; a manager's open items are its record",
    ),
    "compact-when": Choice(
        "Is a running staffer compacted when it is stopped, after the turn in which it brings its records up to date?",
        {
            "when-asked": "only when the stop asks for it, with `session stop --compact`",
            "every-stop": "at every stop, so that its next start resumes from a small context",
        },
        unset="compact only when the stop asks for it, with `--compact`",
    ),
    "rotate-when": Choice(
        "When does a manager give a staffer a new session (`claudestra staff rotate`) rather than resume its old one? "
        "claudestra never rotates a staffer on its own.",
        {
            "task-done": "once its task is done and its records hold everything a successor needs, stop it, then "
            "rotate it; to bring it back after a long time inactive, rotate it, then start it",
            "when-told": "only when the user says so",
            "ask": "ask the user each time",
        },
    ),
    "lifecycle": Text(
        "Anything else about when staffers are stopped, compacted or rotated, in your own words?",
        max_length=2000,
        multiline=True,
        unset="nothing beyond compact-when and rotate-when",
    ),
}


def _model() -> type[BaseModel]:
    """preferences.yaml as a pydantic model: its version, and each preference's value or None."""
    fields: dict = {"version": (int, VERSION)}
    for key, pref in PREFERENCES.items():
        fields[key.replace("-", "_")] = (pref.annotation | None, Field(None, alias=key))
    return create_model("Preferences", __config__=ConfigDict(extra="forbid"), **fields)


MODEL = _model()


def path(config: Path) -> Path:
    return config / FILE


def read_raw(p: Path) -> dict:
    """The file as plain data; one that cannot be read is refused."""
    try:
        raw = yaml.safe_load(p.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise Refused(f"{p.name} cannot be read ({e})") from e
    return raw if isinstance(raw, dict) else {}


def _read(config: Path) -> tuple[dict, list[str]]:
    """Each preference's value, None where it is not chosen or what is written is not a value it takes, and what
    is wrong in the file as written. An older layout is read through its steps; a newer one is refused."""
    p = path(config)
    errors: list[str] = []
    if not p.is_file():
        return dict.fromkeys(PREFERENCES), errors
    raw = read_raw(p)
    version = migrate.PREFERENCES.version_of(raw)
    raw, changed = migrate.PREFERENCES.upgrade(raw, p.name)
    if version < VERSION:
        errors.append(
            f"{p.name} is version {version}; `claudestra config migrate` brings it to version {VERSION}"
            + "".join(f"; {line}" for line in changed)
        )
    wording = {k: f"{{given!r}}, but it {pref.takes}, so it reads as not chosen" for k, pref in PREFERENCES.items()}
    read = schema.read(MODEL, raw, p.name, errors, wording, lambda loc: loc[:1], "is not a preference")
    values = read.model_dump(by_alias=True) if read else {}
    return {k: values.get(k) for k in PREFERENCES}, errors


def written_version(config: Path) -> int | None:
    """The layout preferences.yaml is written in, or None where there is none."""
    p = path(config)
    return migrate.PREFERENCES.version_of(read_raw(p)) if p.is_file() else None


def load(config: Path) -> dict:
    """Each preference's value, or None where the user has not chosen yet."""
    return _read(config)[0]


def problems(config: Path) -> list[str]:
    """What is wrong in the file as written: what cannot be read, a value a preference does not take, a key that is
    not a preference. `claudestra config check` reports them; setting a preference writes the file afresh."""
    try:
        return _read(config)[1]
    except Refused as e:
        return [f"{e}; setting a preference writes it afresh"]


def check(key: str, value) -> None:
    if key not in PREFERENCES:
        raise Refused(f"no preference {key!r}; there are {', '.join(PREFERENCES)}")
    try:
        MODEL.model_validate({key: value})
    except ValidationError:
        raise Refused(f"{key} {PREFERENCES[key].takes}, not {value!r}") from None


def save(config: Path, key: str, value) -> None:
    """Set one preference. The file is written in the current layout only, so an older one is migrated first, at
    the user's terminal, and a newer one is left alone; one that cannot be read is kept aside and written afresh."""
    check(key, value)
    p = path(config)
    try:
        version = written_version(config)
    except Refused:
        version = None
        p.replace(p.with_name(p.name + ".unreadable"))
    if version is not None and version > VERSION:
        raise Refused(f"{p.name} is version {version}, newer than this claudestra; update claudestra")
    if version is not None and version < VERSION:
        raise Refused(
            f"{p.name} is version {version}; the user brings it to version {VERSION} with `claudestra config "
            "migrate` at a terminal before anything in it changes"
        )
    have = {k: v for k, v in load(config).items() if v is not None} if version is not None else {}
    have[key] = value
    write(config, have)


def write(config: Path, values: dict) -> None:
    """The whole file, in the current layout, with the values given (each a preference's)."""
    header = (
        "# The user's preferences for claudestra; written by `claudestra setup` and `claudestra preferences set`.\n"
    )
    atomic_write_text(path(config), header + yaml.safe_dump({"version": VERSION, **values}, sort_keys=False))


def device_scopes_bound(config: Path) -> bool:
    """Whether a device scope stays on its own machine: yes until the user says no."""
    try:
        return load(config).get("device-scopes-machine-bound") != "no"
    except Refused:
        return True


UNBIND = "`claudestra preferences set device-scopes-machine-bound no` allows it, with a warning"
