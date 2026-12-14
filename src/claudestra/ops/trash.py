"""`claudestra trash add`, `restore`, `purge`: remove sessions to a trash and back.

Who may run each is docs/design.md §4; why a trash refuses what it refuses is docs/architecture.md §9. The trash's
layout is portable.py's (TRASH, MANIFEST, trash_into), shared with the other machine. Nothing is deleted
except by purge.
"""

from __future__ import annotations

import datetime as _dt
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .. import config, portable
from ..claude_fs import ClaudeFS
from ..errors import Refused
from ..model import SessionRecord, stores
from ..schema import Manifest, Move
from ..trust import Trust
from ..vocabulary import Tag, Transfer
from .common import (
    guard,
    move_path,
    refuse_if_recent,
    refuse_if_running,
    refuse_link_conflicts,
    remove_tree,
    size,
)


def trash_dir(fs: ClaudeFS) -> Path:
    return fs.root / portable.TRASH


@dataclass
class Plan:
    session: SessionRecord
    items: list[tuple[str, Path]]  # (label, path)
    bytes: int
    tags: frozenset[Tag] = frozenset()  # the session's, recorded in the manifest


def plan(fs: ClaudeFS, trust: Trust, s: SessionRecord, recent_minutes: float) -> Plan:
    """What trashing the session takes, refusing what cannot be done. Who may is the action's to decide."""
    refuse_if_running(fs, s)
    # A crash leaves no pid file, so a session written very recently may still be open somewhere.
    refuse_if_recent(s, recent_minutes)
    st = stores(fs, s, fs.read_meta(fs.transcript(s.homes[0], s.session_id), s.session_id).secondary_ids)
    refuse_link_conflicts(fs, st.paths())
    for p in st.paths():
        guard(fs, p)
    return Plan(
        s,
        st.items,
        sum(size(p) for p in st.paths()),
        trust.tags(s.folder, s.homes[0] if s.homes else None, s.session_id),
    )


def apply(
    fs: ClaudeFS,
    plan: Plan,
    reason: str | None = None,
    moved_to: str | None = None,
    rotated_to: str | None = None,
    moved_by: Transfer | None = None,
) -> Path:
    refuse_if_running(fs, plan.session)  # again: the user may have resumed it while the plan was shown
    try:
        entry = portable.trash_into(
            fs.root,
            plan.session.session_id,
            plan.items,
            plan.session.homes[0],
            plan.session.name,
            reason,
            moved_to,
            plan.tags,
            rotated_to,
            moved_by,
        )
    except FileExistsError as e:
        raise Refused(str(e)) from None
    return entry


def manifest(entry: Path) -> Manifest | None:
    """A trash entry's manifest, or None where it has none that reads."""
    file = entry / portable.MANIFEST
    return config.MANIFEST.read(file).value if file.is_file() else None


def entries(fs: ClaudeFS) -> list[tuple[Path, Manifest | None]]:
    d = trash_dir(fs)
    return [(e, manifest(e)) for e in sorted(d.iterdir()) if e.is_dir()] if d.is_dir() else []


def find_entry(fs: ClaudeFS, token: str) -> tuple[Path, Manifest]:
    if len(token) < 8:
        raise Refused("give a trash entry's name, or 8 or more characters of its session ID")
    hits = [
        (e, mf)
        for e, mf in entries(fs)
        if mf and (e.name == token or e.name.endswith(token) or mf.session_id.startswith(token))
    ]
    if not hits:
        raise Refused(f"no trash entry with a manifest matches {token!r}")
    if len(hits) > 1:
        raise Refused(f"{token!r} matches {len(hits)} entries: {', '.join(e.name for e, _ in hits)}")
    return hits[0]


@dataclass(frozen=True)
class Restore:
    """What restoring an entry takes: the moves still to make, of those its manifest records."""

    entry: Path
    manifest: Manifest
    pending: tuple[Move, ...]

    def describe(self) -> list[str]:
        return [f"would restore {mv.origin}" for mv in self.pending]


def plan_restore(fs: ClaudeFS, token: str) -> Restore:
    """What moving an entry's stores back takes, refusing what cannot go back. What is already back is left out,
    so a restore that failed part way can be run again."""
    entry, mf = find_entry(fs, token)
    sid = mf.session_id
    pending = [mv for mv in mf.moves if not (Path(mv.origin).exists() and not Path(mv.to).exists())]
    back = [Path(mv.origin) for mv in mf.moves if mv not in pending]
    if elsewhere := [p for p in fs.projects.glob(f"*/{sid}.jsonl") if p not in back]:
        raise Refused(f"{sid} has a transcript again at {elsewhere[0]}; restoring would give it two homes")
    for mv in pending:
        src, dst = Path(mv.to), Path(mv.origin)
        if not (src.exists() or src.is_symlink()):
            raise Refused(f"missing from the trash: {src}")
        if dst.exists() or dst.is_symlink():
            raise Refused(f"{dst} already exists; refusing to overwrite it")
        guard(fs, dst)
    return Restore(entry, mf, tuple(pending))


def restore(plan: Restore) -> list[str]:
    """Move an entry's stores back. The manifest is updated after each move, so a restore that fails part way
    can be run again."""
    entry, mf = plan.entry, plan.manifest
    left = mf.moves
    for mv in plan.pending:
        move_path(Path(mv.to), Path(mv.origin))
        left = [m for m in left if m is not mv]
        config.MANIFEST.write(entry / portable.MANIFEST, mf.model_copy(update={"moves": left}))
    (entry / portable.MANIFEST).unlink()
    for d in sorted((p for p in entry.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        d.rmdir()  # only the emptied scaffolding; anything left makes this fail
    entry.rmdir()
    return [f"restored {mv.origin}" for mv in plan.pending]


def moved_to(manifest: Manifest | None) -> str | None:
    """The machine a trashed copy's session went on to, for the copy a send or a fetch leaves behind: as the
    manifest records it, or as the reason written before manifests recorded it says."""
    if not manifest:
        return None
    if manifest.moved_to:
        return manifest.moved_to
    m = re.fullmatch(r"(?:sent to|fetched by) (\S+)", manifest.reason or "")
    return m.group(1) if m else None


def moved_by(manifest: Manifest | None) -> Transfer | None:
    """Which command moved a trashed copy's session on, a send from here or a fetch from there: as the manifest
    records it, or as the reason written before manifests recorded it says."""
    if not manifest:
        return None
    if manifest.moved_by in Transfer:
        return Transfer(manifest.moved_by)
    m = re.match(r"(sent to|fetched by) ", manifest.reason or "")
    return {"sent to": Transfer.SEND, "fetched by": Transfer.FETCH}[m.group(1)] if m else None


def rotated_to(manifest: Manifest | None) -> str | None:
    """The session that took a rotated staffer's place, for the old session its rotation trashed: as the manifest
    records it, or as the reason written before manifests recorded it says."""
    if not manifest:
        return None
    if manifest.rotated_to:
        return manifest.rotated_to
    m = re.fullmatch(r"rotated to (\S+)", manifest.reason or "")
    return m.group(1) if m else None


def why(manifest: Manifest | None) -> str | None:
    """Why the entry is in the trash, when something other than `trash add` put it there: for a copy left behind,
    the machine its session moved to and whether a send from here or a fetch from there moved it."""
    if host := moved_to(manifest):
        how = moved_by(manifest)
        return f"moved to {host}" + (f" by {how}" if how else "")
    return (manifest.reason if manifest else None) or None


def removed_at(manifest: Manifest | None) -> str | None:
    """When the entry was trashed, in local time to the minute, as the manifest records it."""
    try:
        at = _dt.datetime.fromisoformat((manifest.removed_at if manifest else None) or "")
    except ValueError:
        return None
    return at.astimezone().strftime("%Y-%m-%d %H:%M")


@dataclass
class Choice:
    """Which trash entries a purge takes: the entries named, or every entry passing all the filters given."""

    names: tuple[str, ...] = ()
    older_than_days: float | None = None
    moved: bool = False  # a copy left behind when its session moved to another machine, by send or fetch
    moved_to: tuple[str, ...] = ()  # the same, to one of these machines
    rotated: bool = False  # a staffer's old session, trashed when it was rotated

    @property
    def filtered(self) -> bool:
        return self.older_than_days is not None or self.moved or bool(self.moved_to) or self.rotated


def purgeable(fs: ClaudeFS, choice: Choice) -> list[Path]:
    """The entries a purge would delete, refusing a choice that names entries and filters too, or neither."""
    if choice.names and choice.filtered:
        raise Refused("name entries, or filter them with --older-than, --moved, --moved-to and --rotated, not both")
    if choice.names:
        found: dict[Path, None] = {}
        for token in choice.names:
            exact = [e for e, _ in entries(fs) if e.name == token]  # so an entry without a manifest can be named
            found[exact[0] if exact else find_entry(fs, token)[0]] = None
        return list(found)
    if not choice.filtered:
        raise Refused("say which entries to purge: name them, or give --older-than, --moved, --moved-to or --rotated")
    if choice.older_than_days is not None and choice.older_than_days < 1:
        raise Refused("--older-than must be at least 1 day")
    cutoff = time.time() - (choice.older_than_days or 0) * 86400
    to = {h.lower() for h in choice.moved_to}
    return [
        e
        for e, mf in entries(fs)
        if Tag.NO_PURGE not in (mf.tags if mf else ())  # deleted only when named
        and (choice.older_than_days is None or e.stat().st_mtime < cutoff)
        and (not (choice.moved or to) or (host := moved_to(mf)) is not None and (not to or host.lower() in to))
        and (not choice.rotated or rotated_to(mf) is not None)
    ]


def purge(fs: ClaudeFS, doomed: list[Path]) -> list[str]:
    """Delete exactly the entries given, as `purgeable` chose them and the user was shown."""
    root = trash_dir(fs).resolve()
    out = []
    for e in doomed:
        if e.resolve().parent != root:
            raise Refused(f"refusing {e}: not directly inside the trash")
        out.append(f"deleted {e.name} ({size(e) / 1e6:.2f} MB)")
        remove_tree(e)
    return out
