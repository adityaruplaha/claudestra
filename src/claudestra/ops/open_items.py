"""Open items, on the files: `open-items.d/<manager's session ID>.yaml` in the config folder, one file per
manager, written by claudestra on the machine the manager lives on and nowhere else, so that a synced config
folder never has two machines writing one file (docs/architecture.md §6.7). Who may change them is the actions' to
decide (actions/open_items_*.py).

An item is the summary of a piece of open work in a manager's project: a ULID, a title, a short description,
its state, what it waits on, the specialist holding it, and where the project tracks it in detail. A finished
item is deleted, by its manager once it has checked the work is done; claudestra's log keeps the history.
Session IDs written in an item (`held_by`, `waiting_on`) are read through the staff's history, so one written
before a `staff rotate` still reaches the staffer.
"""

from __future__ import annotations

import os
import time
from collections.abc import Collection
from pathlib import Path

from .. import config
from ..errors import Refused
from ..schema import OpenItem, OpenItems
from ..trust import StaffFile, Trust
from ..vocabulary import Awaited

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
SHORT = 8  # the characters of a ULID a table shows: its last, since its first are the time it was made
MIN_TOKEN = 6  # the fewest characters of a ULID's end that name an item


def new_id(now_ms: int | None = None) -> str:
    """A ULID: 48 bits of milliseconds since the epoch, then 80 random bits, in Crockford's base 32."""
    n = ((now_ms if now_ms is not None else time.time_ns() // 1_000_000) << 80) | int.from_bytes(os.urandom(10))
    return "".join(CROCKFORD[(n >> (5 * i)) & 31] for i in reversed(range(26)))


def made_at(ulid: str) -> float:
    """When an item was made, in seconds since the epoch, from its ULID."""
    ms = 0
    for ch in ulid[:10]:
        ms = ms * 32 + CROCKFORD.index(ch)
    return ms / 1000


def path(config_dir: Path, sid: str) -> Path:
    return config_dir / config.OPEN_ITEMS_DIR / f"{sid}.yaml"


def read(config_dir: Path, sid: str) -> list[OpenItem]:
    """A manager's items; none where it has no file. A file that does not read is refused, saying why."""
    held = config.OPEN_ITEMS.read(path(config_dir, sid))
    if held.text is None:
        return []
    if held.value is None:
        raise Refused("; ".join(held.errors))
    return held.value.items


def _files(config_dir: Path) -> list[Path]:
    return [f for kind, f in config.files(config_dir) if kind is config.OPEN_ITEMS]


def every(config_dir: Path) -> dict[str, list[OpenItem]]:
    """Every manager's items, by the session ID its file is named by. A file that does not read costs only its
    own items, and `problems` says why."""
    found = {f.stem: config.OPEN_ITEMS.read(f).value for f in _files(config_dir)}
    return {sid: held.items for sid, held in found.items() if held is not None}


def problems(config_dir: Path) -> list[str]:
    """What does not read in the managers' files, a line each: `claudestra config check` reports them."""
    return [line for f in _files(config_dir) for line in config.OPEN_ITEMS.read(f).errors]


def write(config_dir: Path, sid: str, items: list[OpenItem]) -> str | None:
    """Write a manager's items, oldest first; no items, no file. Returns the text before, for `restore` (None if
    there was no file)."""
    p = path(config_dir, sid)
    if items:
        return config.OPEN_ITEMS.write(p, OpenItems(items=sorted(items, key=lambda i: i.id)))
    before = p.read_text() if p.is_file() else None
    p.unlink(missing_ok=True)
    return before


def restore(config_dir: Path, sid: str, before: str | None) -> None:
    config.OPEN_ITEMS.restore(path(config_dir, sid), before)


def find(config_dir: Path, token: str) -> tuple[str, OpenItem]:
    """The item a ULID, or a unique ending of it of MIN_TOKEN or more characters, names, with its owner."""
    t = token.strip().upper()
    if len(t) < MIN_TOKEN:
        raise Refused(f"give an item's ULID, or the last {MIN_TOKEN} or more characters of it")
    hits = [(sid, i) for sid, items in every(config_dir).items() for i in items if i.id.endswith(t)]
    if not hits:
        raise Refused(f"no open item's ULID ends {t}")
    if len(hits) > 1:
        raise Refused(f"{t} ends {len(hits)} items' ULIDs: {', '.join(i.id for _, i in hits)}")
    return hits[0]


def follow(config_dir: Path, old: str, new: str) -> None:
    """A rotated manager's items go with it: its file is renamed to the new session's ID (and back, for an undo).
    A rotate runs on the machine the manager lives on, which is the one that writes the file."""
    if (p := path(config_dir, old)).exists():
        dst = path(config_dir, new)
        if dst.exists():
            raise Refused(f"{dst} exists already")
        p.rename(dst)


def owner_problem(trust: Trust, sessions: Collection[str], sid: str) -> str | None:
    """Why the session cannot hold open items written here, if it cannot: only a manager holds them (a folder
    or device scope), and its file is written only on the machine it lives on."""
    sf = trust.staff_file(sid)
    if sf is None:
        return f"{sid} is not on the staff"
    if trust.scope(sid) is None:
        return f"{sf.name!r} is a specialist; open items are its manager's to hold"
    if sid not in sessions:
        others = [str(h) for h in sf.folders]
        return f"{sf.name!r} lives on {' or '.join(others) or 'no machine'}, not here; change its open items there"
    return None


# --- the projects items belong to -------------------------------------------------------------------


def manager_of(trust: Trust, sf: StaffFile, here: Collection[str]) -> StaffFile | None:
    """The manager whose project a specialist's work is: its nearest folder manager on the machine it lives on,
    or with none, that machine's device scope (`Trust.boss`). A sub-manager's project is its own, so the nearest
    is the one. `here` is the sessions with a transcript on this machine."""
    return trust.boss(sf, here)


def in_project(trust: Trust, owner: str, sid: str, here: Collection[str]) -> bool:
    """Whether the staffer `sid` is a specialist in manager `owner`'s project, here."""
    sf = trust.staffer_now(sid)
    if sf is None or trust.scope(sf.session) is not None or sf.folder is None:
        return False
    m = manager_of(trust, sf, here)
    return m is not None and m.session == owner


def resolve_wait(trust: Trust, value: str | None) -> str | None:
    """`waiting_on` as written: user, upstream, a staffer's session ID (given by name or ID), or none."""
    if value in (None, "", "none", "-"):
        return None
    if value in Awaited:
        return Awaited(value)
    sf = trust.named(value) or trust.staffer_now(value)
    if sf is None:
        raise Refused(f"waiting on {value!r}: give user, upstream, none, or a staffer's name")
    return sf.session
