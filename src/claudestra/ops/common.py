"""What every mutating operation shares: the lock, the log, the path guard, the
refusals, and a journal that undoes a half-finished operation.

Every mutating command takes the lock, refuses rather than guesses, shows its plan first, and is logged
(docs/architecture.md §5). claudestra's own state is its log, its lock and the backups of what it rewrites.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import fcntl
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import portable
from ..claude_fs import ClaudeFS
from ..context import Context
from ..errors import Refused
from ..model import SessionRecord
from ..schema import AsText
from ..vocabulary import Outcome

LIVE_JOB_STATES = ("running", "working", "blocked")


@contextlib.contextmanager
def locked() -> Iterator[None]:
    """claudestra's lock, without waiting: a second claudestra that wants to change something is refused."""
    state = Context.current().paths.state
    state.mkdir(parents=True, exist_ok=True)
    with open(state / "lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused(
                "another claudestra is changing something on this machine; try again when it has finished"
            ) from None
        yield


class LogEntry(BaseModel):
    """One line of claudestra's log: when, who did what to which session, and what came of it. A line holds only
    what its writer knew, so every field may be absent, and whatever else a line holds is kept. The last four
    fields are a transfer's, which it writes in the log of the machine at its other end."""

    model_config = ConfigDict(frozen=True, extra="allow", populate_by_name=True)
    at: AsText = ""  # local time, to the second, with its UTC offset
    caller: AsText = ""  # who did it, as `Caller.describe` says
    action: AsText = ""
    subject: AsText = ""  # the session it was done to, by its ID, or a trash entry's name
    detail: AsText = ""  # a sentence for a person; nothing reads it
    outcome: Outcome | None = None  # how a start or a stop ended
    session: str | None = None  # the session a transfer moved
    source: str | None = Field(default=None, validation_alias="from", serialization_alias="from")  # host:folder
    to: str | None = None  # host:folder
    files: int | None = None  # how many it copied

    def written(self) -> dict[str, Any]:
        """The line as it is written: the fields it has."""
        return self.model_dump(mode="json", by_alias=True, exclude_unset=True, exclude_none=True)


@dataclass(frozen=True)
class Logged:
    """What an action knows of its own log entry: the session or trash entry it was done to, a sentence about
    what was done, and how it ended, where that is something code reads."""

    subject: str = ""
    detail: str = ""
    outcome: Outcome | None = None
    verb: str = ""  # for a step of an action made of others' actions: the step's own verb, which it is logged under


def write_log(caller: str, action: str, logged: Logged) -> None:
    """Add a line to claudestra's log: `Action.perform` writes one for each action that ran, under its verb."""
    entry = LogEntry(
        at=portable.now_local(),
        caller=caller,
        action=logged.verb or action,
        subject=logged.subject,
        detail=logged.detail,
        outcome=logged.outcome,
    )
    portable.log_line(Context.current().paths.state, entry.written())


# A log may hold lines an older claudestra wrote, which name an action more shortly than its verb: each such name,
# with the verb it stands for, so that a reader finds a session's hires, renames and the rest in lines written
# either way.
SHORTER_NAMES = {
    "start": "session start",
    "stop": "session stop",
    "spawn": "session spawn",
    "type": "session type",
    "compact": "session compact",
    "rename": "session rename",
    "move": "session move",
    "send": "session send",
    "fetch": "session fetch",
    "hire": "staff hire",
    "dismiss": "staff dismiss",
    "rotate": "staff rotate",
    "describe": "staff describe",
    "local-folder assign": "staff local-folder assign",
    "local-folder remove": "staff local-folder remove",
    "trash": "trash add",
    "restore": "trash restore",
    "purge": "trash purge",
}


def verb_of(entry: LogEntry) -> str:
    """The verb of the action a line records, whichever way the line names it."""
    return SHORTER_NAMES.get(entry.action, entry.action)


def read_log() -> list[LogEntry]:
    """Every line of claudestra's log on this machine, oldest first. A line that is not an entry is passed over."""
    try:
        lines = (Context.current().paths.state / "log").read_text().splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        with contextlib.suppress(ValueError, ValidationError):
            entries.append(LogEntry.model_validate(json.loads(line)))
    return entries


def backup_dir(what: str, session_id: str) -> Path:
    """Where an operation keeps copies of the files it rewrites, outside the trash."""
    return Context.current().paths.state / "backups" / f"{portable.stamp()}-{what}-{session_id}"


def guard(fs: ClaudeFS, p: Path) -> None:
    """A path claudestra may move: inside ~/.claude, and never a project's auto-memory."""
    root = fs.root.resolve()
    rp = p.parent.resolve() / p.name  # the entry itself, not what a symlink there points to
    if p.name == ".." or not rp.is_relative_to(root) or "memory" in rp.relative_to(root).parts:
        raise Refused(f"refusing {rp}: outside ~/.claude, or inside a memory folder")


def size(p: Path) -> int:
    """Bytes on disk, counting a symlink as itself and never following one."""
    if p.is_symlink() or p.is_file():
        return p.lstat().st_size
    return sum(f.lstat().st_size for f in p.rglob("*") if f.is_symlink() or f.is_file())


def refuse_link_conflicts(fs: ClaudeFS, paths: list[Path]) -> None:
    """Refuse to move `paths` when that would break or split a symlink: a link inside them, or a link
    elsewhere pointing into them. Two sessions then share the file, and the user settles which owns it."""
    found = []
    roots = [p.parent.resolve() / p.name for p in paths]
    for link, target, dangling in fs.links():
        if any(link == r or link.is_relative_to(r) for r in roots):
            found.append(f"{link} is a symlink (to {target}{', which is missing' if dangling else ''})")
        elif not dangling and any((real := link.resolve()) == r or real.is_relative_to(r) for r in roots):
            found.append(f"{real} is the target of the symlink {link}")
    if found:
        raise Refused(
            "; ".join(found[:3])
            + ("; and more" if len(found) > 3 else "")
            + ". Settle which session owns the file first"
        )


def refuse_if_running(fs: ClaudeFS, s: SessionRecord) -> None:
    """Refuse a session that runs, read from the disk now rather than from a model built earlier."""
    if pid := portable.running_pid(fs.sessions, fs.proc, s.session_id):
        raise Refused(f"{s.session_id} is running (pid {pid}); stop it first")
    if any(j.state in LIVE_JOB_STATES for j in s.jobs):
        raise Refused(f"{s.session_id} has a live background job; stop it with claude agents first")


def refuse_if_recent(
    s: SessionRecord,
    recent_minutes: float,
    then: str = "wait, or pass --recent-minutes 0 if the user is sure it is closed",
) -> None:
    """Refuse a session whose transcript was written less than `recent_minutes` ago, saying what to do `then`,
    unless claudestra stopped it after that write, which shows it closed."""
    if (age := (time.time() - s.mtime) / 60) < recent_minutes and not stopped_since_written(s):
        raise Refused(f"{s.session_id} was written {age:.0f} min ago; {then}")


def stopped_since_written(s: SessionRecord) -> bool:
    """Whether claudestra's log on this machine has it stopping the session (or clearing its window once it had
    exited) no earlier than the last write to its transcript. A line says so by its outcome, whichever action
    wrote it and under whatever name. The log keeps whole seconds."""
    about = (e for e in reversed(read_log()) if e.subject == s.session_id)
    last = next((e for e in about if e.outcome in (Outcome.STOPPED, Outcome.CLEARED)), None)
    try:
        return last is not None and _dt.datetime.fromisoformat(last.at).timestamp() >= int(s.mtime)
    except ValueError:
        return False


def move_path(src: Path, dst: Path) -> None:
    try:
        portable.move_into(src, dst)
    except FileExistsError as e:
        raise Refused(str(e)) from None


class Journal:
    """The moves an operation has made, so a failure part way puts every one of them back."""

    def __init__(self) -> None:
        self.done: list[tuple[Path, Path]] = []

    def move(self, src: Path, dst: Path) -> None:
        move_path(src, dst)
        self.done.append((src, dst))

    def undo(self) -> list[str]:
        """Move everything back, newest first; what could not go back is returned, not raised."""
        stuck = []
        for src, dst in reversed(self.done):
            try:
                portable.move_into(dst, src)
            except OSError as e:
                stuck.append(f"{dst} -> {src}: {e}")
        self.done.clear()
        return stuck


def remove_tree(root: Path) -> None:
    """Delete a folder that is known to hold only files and folders: unlink files, then rmdir bottom-up,
    so anything unexpected makes it fail rather than be destroyed."""
    for f in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if f.is_symlink() or f.is_file():
            f.unlink()
        elif f.is_dir():
            f.rmdir()
    root.rmdir()
