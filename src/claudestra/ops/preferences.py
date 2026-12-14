"""Reading and setting the user's preferences (docs/architecture.md §6.6): `preferences.yaml` in the config folder,
kept in step between machines with the rest of it, through the one declaration of the file (config.PREFERENCES);
what the preferences are is preferences.py's. `claudestra setup` asks each one; sessions read them with
`claudestra preferences`, since the config folder is closed to them. "ask" leaves the choice to the user each time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .. import config
from ..errors import Refused
from ..preferences import MODEL, PREFERENCES


def path(config_dir: Path) -> Path:
    return config_dir / config.PREFERENCES_FILE


def load(config_dir: Path) -> dict[str, Any]:
    """Each preference's value, or None where the user has not chosen yet or what is written is not a value it
    takes. An older layout is read through its steps; a file that cannot be read, or a newer one, is refused."""
    read = config.PREFERENCES.read(path(config_dir))
    if read.value is None:
        raise Refused(read.errors[0])
    chosen = read.value.model_dump(by_alias=True)
    return {key: chosen.get(key) for key in PREFERENCES}


def problems(config_dir: Path) -> list[str]:
    """What is wrong in the file as written: what cannot be read, a value a preference does not take, a key that is
    not a preference. `claudestra config check` reports them; setting a preference writes the file afresh."""
    read = config.PREFERENCES.read(path(config_dir))
    if read.value is None:
        return [f"{read.errors[0]}; setting a preference writes it afresh"]
    return read.errors


def check(key: str, value: Any) -> None:
    if key not in PREFERENCES:
        raise Refused(f"no preference {key!r}; there are {', '.join(PREFERENCES)}")
    try:
        MODEL.model_validate({key: value})
    except ValidationError:
        raise Refused(f"{key} {PREFERENCES[key].takes}, not {value!r}") from None


def save(config_dir: Path, key: str, value: Any) -> str | None:
    """Set one preference, keeping the others that read; returns the file's text before, for an undo. The file is
    written in the current layout only, so an older one is migrated first, at the user's terminal, and a newer one
    is left alone; one that cannot be read is kept aside and written afresh."""
    check(key, value)
    p = path(config_dir)
    read = config.PREFERENCES.read(p)
    if read.text is not None and read.version is None:
        p.replace(p.with_name(p.name + ".unreadable"))
    chosen = read.value.model_dump(by_alias=True) if read.value is not None else {}
    config.PREFERENCES.write(p, MODEL.model_validate(chosen | {key: value}))
    return read.text


def restore(config_dir: Path, before: str | None) -> None:
    """Put preferences.yaml back as it was before a preference was set."""
    config.PREFERENCES.restore(path(config_dir), before)


def device_scopes_bound(config_dir: Path) -> bool:
    """Whether a device scope stays on its own machine: yes until the user says no."""
    try:
        return load(config_dir).get("device-scopes-machine-bound") != "no"
    except Refused:
        return True


UNBIND = "`claudestra preferences set device-scopes-machine-bound no` allows it, with a warning"
