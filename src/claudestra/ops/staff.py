"""Hiring and dismissing, on the files: staff.d/<id>.yaml written by claudestra, and moved to
staff-dismissed.d/ and back. Who may is the actions' to decide (actions/hire.py, actions/dismiss.py)."""

from __future__ import annotations

from pathlib import Path

import yaml

from ..caller import Refused
from ..portable import atomic_write_text
from ..trust import DISMISSED, STAFF, STAFF_HEADER


def staff_path(config: Path, sid: str) -> Path:
    return config / STAFF / f"{sid}.yaml"


def dismissed_path(config: Path, sid: str) -> Path:
    return config / DISMISSED / f"{sid}.yaml"


def dismissed(config: Path, sid: str) -> dict | None:
    """A dismissed staffer's staff file as it was, or None if it was never dismissed."""
    p = dismissed_path(config, sid)
    if not p.is_file():
        return None
    raw = yaml.safe_load(p.read_text()) or {}
    if not isinstance(raw, dict):
        raise Refused(f"{p} is not a mapping; fix it by hand first")
    return raw


def emit(
    name: str,
    folders: dict[str, str],
    description: str,
    history: list[dict] | None = None,
    pending_rotation: dict | None = None,
) -> str:
    """A staff file in claudestra's layout: the header, then name, folder per machine, description, the sessions
    it had before, each with only the fields it has, and a rotation pending."""
    raw: dict = {"name": name, "folder": dict(folders), "description": description}
    if history:
        raw["history"] = [{k: v for k, v in h.items() if v} for h in history]
    if pending_rotation:
        raw["pending_rotation"] = {k: v for k, v in pending_rotation.items() if v}
    return STAFF_HEADER + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=100)


def unwritten(staff: list) -> list:
    """The staff files claudestra did not write, by their missing header: `config migrate` rewrites them."""
    return [sf for sf in staff if not sf.file.read_text().startswith(STAFF_HEADER)]


def rewritten(sf) -> str:
    """A staff file as claudestra would write it, from what it says; comments and keys no staff file holds go."""
    return emit(sf.name, sf.folders, sf.description, sf.history, sf.pending_rotation)


def hand_written(text: str) -> bool:
    """Whether a staff file holds comment lines of its own, which rewriting it drops."""
    return any(line.lstrip().startswith("#") for line in text.splitlines())


def hire(config: Path, sid: str, name: str, folders: dict[str, str], description: str) -> None:
    """Write the staff file; a dismissed one for the same session is removed, since it is now this."""
    p = staff_path(config, sid)
    if p.exists():
        raise Refused(f"{p} exists already")
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(p, emit(name, folders, description))
    if (d := dismissed_path(config, sid)).exists():
        d.unlink()


def unhire(config: Path, sid: str, was_dismissed: str | None) -> None:
    """Undo a hire: remove the staff file, and put back the dismissed one it replaced."""
    if was_dismissed is not None:
        d = dismissed_path(config, sid)
        d.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(d, was_dismissed)
    staff_path(config, sid).unlink()


def add_history(file: Path, old: str, when: str, reason: str | None) -> None:
    """Add a session the staffer had before to the end of its staff file's history."""
    from ..trust import StaffFile, update_staff_file

    entry = {"session": old, "rotated": when, **({"reason": reason} if reason else {})}
    update_staff_file(StaffFile(file, "", "", None, {}, ""), lambda raw: raw.setdefault("history", []).append(entry))


def set_pending_rotation(file: Path, entry: dict | None) -> dict | None:
    """Log the rotation a staffer's next start carries out in its staff file, or with None drop it. Returns the one
    it replaces, or None."""
    from ..trust import StaffFile, update_staff_file

    before: dict = {}

    def change(raw: dict) -> None:
        before["was"] = raw.pop("pending_rotation", None)
        if entry is not None:
            raw["pending_rotation"] = entry

    update_staff_file(StaffFile(file, "", "", None, {}, ""), change)
    return before["was"]


def rehome(config: Path, old: str, new: str, when: str | None = None, reason: str | None = None) -> str:
    """Move a staff file to another session's ID, for a rotate, adding the old session to its history (at the time
    `when`) so that an ID written before still reaches the staffer, and dropping the rotation it carries out.
    Returns the file's text before, which `unrehome` puts back."""
    src, dst = staff_path(config, old), staff_path(config, new)
    if dst.exists():
        raise Refused(f"{dst} exists already")
    before = src.read_text()
    src.rename(dst)
    if when is not None:
        add_history(dst, old, when, reason)
    set_pending_rotation(dst, None)
    return before


def unrehome(config: Path, old: str, new: str, before: str) -> None:
    """Undo a rehome: the staff file back under the old ID, as it was."""
    atomic_write_text(staff_path(config, old), before)
    staff_path(config, new).unlink()


def dismiss(config: Path, sid: str) -> str | None:
    """Move the staff file to staff-dismissed.d/, exactly as it is, over any older dismissed copy, whose text
    it returns for an undo. The staff file is the newer: hiring removes the dismissed copy it came from."""
    src, dst = staff_path(config, sid), dismissed_path(config, sid)
    older = dst.read_text() if dst.exists() else None
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.replace(dst)
    return older


def undismiss(config: Path, sid: str, older: str | None = None) -> None:
    """Undo a dismissal: move the file back, exactly as it was, and put back any older dismissed copy."""
    dismissed_path(config, sid).rename(staff_path(config, sid))
    if older is not None:
        atomic_write_text(dismissed_path(config, sid), older)
