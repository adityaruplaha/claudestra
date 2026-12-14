"""Remote Control for every session, which claudestra requires (docs/architecture.md §7.1).

Claude Code reads `remoteControlAtStartup` as tested against 2.1.300: `false` in a folder's own settings
(`.claude/settings.json` or `settings.local.json`) turns it off there, whatever else says; otherwise the first
of managed settings, the user's settings and the older copy in `~/.claude.json` that sets it decides; a
folder's settings cannot turn it on. `claudestra install remote-control` sets it in the user's settings.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..claude_fs import ClaudeFS
from ..errors import Refused
from ..portable import atomic_write_text
from . import guard

KEY = "remoteControlAtStartup"


def _value(path: Path) -> bool | None:
    """What a settings file sets it to; None where it does not, or cannot be read."""
    try:
        v = guard.read_settings(path).get(KEY)
    except Refused:
        return None
    return v if isinstance(v, bool) else None


def effective(fs: ClaudeFS) -> tuple[bool | None, str]:
    """What sets it for a folder with no setting of its own, and where that comes from."""
    managed = [(v, str(p)) for p in guard.managed_files() if (v := _value(p)) is not None]
    if managed:
        return managed[-1][0], f"managed settings ({managed[-1][1]})"
    for path, label in ((guard.settings_path(fs), "the user's settings"), (fs.config, "~/.claude.json")):
        if (v := _value(path)) is not None:
            return v, f"{label} ({path})"
    return None, "nothing sets it"


def off_in(fs: ClaudeFS, folder: Path) -> list[Path]:
    """The settings files in `folder` that turn it off there."""
    user = guard.settings_path(fs).resolve()
    files = [folder / ".claude" / "settings.json", folder / ".claude" / "settings.local.json"]
    return [p for p in files if p.resolve() != user and _value(p) is False]


def problems(fs: ClaudeFS, folders: list[Path]) -> list[str]:
    """Why some session here would start without Remote Control: none if every one starts with it."""
    out = []
    value, source = effective(fs)
    if value is False:
        out.append(f"{source} turns it off")
    elif value is None:
        out.append("nothing turns it on, so it is left to Claude Code's default")
    out += [f"{p} turns it off in {folder}" for folder in folders for p in off_in(fs, folder)]
    return out


def plan_enable(fs: ClaudeFS) -> tuple[Path, dict | None]:
    """The user's settings file, and what it holds once Remote Control is on in it, the rest kept; None where it
    is on there already. Refused where managed settings turn it off."""
    path = guard.settings_path(fs)
    for p in guard.managed_files():
        if _value(p) is False:
            raise Refused(f"managed settings turn Remote Control off ({p}); only whoever manages them can change that")
    data = guard.read_settings(path)
    return path, None if data.get(KEY) is True else {**data, KEY: True}


def enable(path: Path, settings: dict) -> None:
    """Write the user's settings with Remote Control on."""
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(settings, indent=2) + "\n")
