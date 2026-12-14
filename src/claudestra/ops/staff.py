"""The staff files, on disk: staff.d/<id>.yaml written by claudestra, changed through the one declaration of the
kind (config.STAFF), and moved to staff-dismissed.d/ and back. Every change of a staff file is made here: an edit
of what it says, validated as it is written, giving back the text before, which `restore` puts back. Who may is
the actions' to decide (actions/staff_hire.py, actions/staff_dismiss.py)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .. import config
from ..errors import Refused
from ..schema import PendingRotation, Rotation, StaffEntry
from ..trust import tilde

Edit = Callable[[StaffEntry], StaffEntry]


def staff_path(config_dir: Path, sid: str) -> Path:
    return config_dir / config.STAFF_DIR / f"{sid}.yaml"


def dismissed_path(config_dir: Path, sid: str) -> Path:
    return config_dir / config.DISMISSED_DIR / f"{sid}.yaml"


def dismissed(config_dir: Path, sid: str) -> StaffEntry | None:
    """What a dismissed staffer's staff file says, as it was, or None if it was never dismissed."""
    p = dismissed_path(config_dir, sid)
    if not p.is_file():
        return None
    read = config.STAFF.read(p)
    if read.value is None:
        raise Refused(f"{'; '.join(read.errors)}; fix it by hand first")
    return read.value


# --- changing what a staff file says -------------------------------------------------------------------------------


def update(file: Path, edit: Edit) -> str | None:
    """Apply `edit` to what the staff file at `file` says and write it back; returns its text before."""
    return config.STAFF.change(file, edit)


def restore(file: Path, before: str | None) -> None:
    """Put the staff file at `file` back as it was before a change."""
    config.STAFF.restore(file, before)


def set_name(file: Path, name: str) -> str | None:
    """The staffer's name becomes `name`."""
    return update(file, lambda entry: entry.model_copy(update={"name": name}))


def set_description(file: Path, description: str) -> str | None:
    """What the staffer works on becomes `description`."""
    return update(file, lambda entry: entry.model_copy(update={"description": description}))


def set_folder(file: Path, host: str, folder: Path, home: Path) -> str | None:
    """The staffer's folder on `host` (matched without regard to case) becomes `folder`, written with ~ for the
    home folder there."""

    def edit(entry: StaffEntry) -> StaffEntry:
        key = next((h for h in entry.folders if h.lower() == host.lower()), host)
        return entry.model_copy(update={"folders": entry.folders | {key: tilde(folder, home)}})

    return update(file, edit)


def remove_folder(file: Path, host: str) -> str | None:
    """The staffer has no folder on `host` (matched without regard to case)."""

    def edit(entry: StaffEntry) -> StaffEntry:
        kept = {h: f for h, f in entry.folders.items() if h.lower() != host.lower()}
        return entry.model_copy(update={"folders": kept})

    return update(file, edit)


def add_history(file: Path, past: Rotation) -> str | None:
    """A session the staffer had before is added to the end of its history."""
    return update(file, lambda entry: entry.model_copy(update={"history": [*entry.history, past]}))


def set_pending_rotation(file: Path, pending: PendingRotation | None) -> PendingRotation | None:
    """Log the rotation a staffer's next start carries out in its staff file, or with None drop it. Returns the one
    it replaces, or None."""
    replaced: list[PendingRotation | None] = []

    def edit(entry: StaffEntry) -> StaffEntry:
        replaced.append(entry.pending_rotation)
        return entry.model_copy(update={"pending_rotation": pending})

    update(file, edit)
    return replaced[0]


# --- hiring, dismissing and rotating: the file itself comes, goes or moves -------------------------------------------


def hire(config_dir: Path, sid: str, name: str, folders: dict[str, str], description: str) -> str | None:
    """Write the staff file; a dismissed one for the same session is removed, since it is now this, and its text
    returned, which `unhire` puts back."""
    p, d = staff_path(config_dir, sid), dismissed_path(config_dir, sid)
    if p.exists():
        raise Refused(f"{p} exists already")
    was_dismissed = d.read_text() if d.exists() else None
    config.STAFF.write(p, StaffEntry(name=name, folders=folders, description=description))
    d.unlink(missing_ok=True)
    return was_dismissed


def unhire(config_dir: Path, sid: str, was_dismissed: str | None) -> None:
    """Undo a hire: remove the staff file, and put back the dismissed one it replaced."""
    if was_dismissed is not None:
        config.STAFF.restore(dismissed_path(config_dir, sid), was_dismissed)
    staff_path(config_dir, sid).unlink()


def rehome(config_dir: Path, old: str, new: str, when: str, reason: str) -> str:
    """Move a staff file to another session's ID, for a rotate, adding the old session to its history (at the time
    `when`) so that an ID written before still reaches the staffer, and dropping the rotation it carries out.
    Returns the file's text before, which `unrehome` puts back."""
    src, dst = staff_path(config_dir, old), staff_path(config_dir, new)
    if dst.exists():
        raise Refused(f"{dst} exists already")
    before = src.read_text()
    src.rename(dst)
    past = Rotation(session=old, rotated=when, reason=reason)
    update(dst, lambda entry: entry.model_copy(update={"history": [*entry.history, past], "pending_rotation": None}))
    return before


def unrehome(config_dir: Path, old: str, new: str, before: str) -> None:
    """Undo a rehome: the staff file back under the old ID, as it was."""
    config.STAFF.restore(staff_path(config_dir, old), before)
    staff_path(config_dir, new).unlink()


def dismiss(config_dir: Path, sid: str) -> str | None:
    """Move the staff file to staff-dismissed.d/, exactly as it is, over any older dismissed copy, whose text
    it returns for an undo. The staff file is the newer: hiring removes the dismissed copy it came from."""
    src, dst = staff_path(config_dir, sid), dismissed_path(config_dir, sid)
    older = dst.read_text() if dst.exists() else None
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.replace(dst)
    return older


def undismiss(config_dir: Path, sid: str, older: str | None = None) -> None:
    """Undo a dismissal: move the file back, exactly as it was, and put back any older dismissed copy."""
    dismissed_path(config_dir, sid).rename(staff_path(config_dir, sid))
    if older is not None:
        config.STAFF.restore(dismissed_path(config_dir, sid), older)
