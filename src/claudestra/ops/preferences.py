"""Reading and writing the user's preferences (docs/architecture.md §6.6): `preferences.yaml` in the config folder,
kept in step between machines with the rest of it; what the preferences are is preferences.py's. `claudestra setup` asks each one; sessions read them with `claudestra
preferences`, since the config folder is closed to them. "ask" leaves the choice to the user each time.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from .. import layouts, schema
from ..errors import Refused
from ..portable import atomic_write_text
from ..preferences import MODEL, PREFERENCES

FILE = "preferences.yaml"
VERSION = layouts.PREFERENCES.version  # preferences.yaml's layout (layouts.py)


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
    version = layouts.PREFERENCES.version_of(raw)
    raw, changed = layouts.PREFERENCES.upgrade(raw, p.name)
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
    return layouts.PREFERENCES.version_of(read_raw(p)) if p.is_file() else None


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
