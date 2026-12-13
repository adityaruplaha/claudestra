"""`claudestra tags`: the tags on folders and sessions, which limit what may be done to the sessions they cover
(docs/design.md §5). At a terminal it picks what to tag and ticks the tags, the current ones ticked to begin
with; `--add`, `--remove` and `--set` change them without asking which. Given no change, it lists what is tagged.

One target's change is one action, all or nothing. `--add` and `--remove` may name several targets, each changed
on its own: those that may be are, and the rest are reported."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from ..actions.tags import Tags
from ..context import Context
from ..trust import tilde
from ..vocabulary import Tag
from . import listing, select
from .base import app
from .output import Changes, Shown
from .ui import OPTIONS, interactive

TARGETS = select.Taggable(many=True)
TICK = select.OneOf({t.value: t.meaning for t in Tag}, "a tag", "Its tags:", many=True)
TagList = Annotated[
    str | None,
    typer.Option(help=f"Tags, comma-separated: {', '.join(Tag)}.", show_default=False),
]


def _tags(text: str | None) -> frozenset[str]:
    return frozenset(t.strip() for t in text.split(",") if t.strip()) if text else frozenset()


def _now(target: Path | str, host: str | None) -> frozenset[str]:
    """The tags a folder or session carries itself now, as trust.yaml writes them."""
    c = Context.current()
    if isinstance(target, str):
        return c.trust.session_tags.get(target, frozenset())
    mc = c.trust.machines.get((host or c.machine.hostname).lower())
    written = tilde(target, mc.home) if mc else str(target)
    return dict(c.trust.protected_raw.get(mc.hostname if mc else "", [])).get(written, frozenset())


def _list() -> Shown:
    c = Context.current()
    rows = [("folder", f, h, tags) for h, entries in c.trust.protected_raw.items() for f, tags in entries]
    rows += [("session", sid, c.name_of(sid) or "-", tags) for sid, tags in c.trust.session_tags.items()]
    return listing.Listing(
        [
            listing.Column("", lambda r: listing.dim(r[0])),
            listing.Column("session", lambda r: listing.short_id(r[1]) if r[0] == "session" else ""),
            listing.Column("folder or name", lambda r: listing.name(r[1] if r[0] == "folder" else r[2])),
            listing.Column("machine", lambda r: r[2] if r[0] == "folder" else ""),
            listing.Column("tags", lambda r: listing.tag_set(r[3])),
        ],
        lambda r: {"kind": r[0], r[0]: r[1], "machine" if r[0] == "folder" else "name": r[2], "tags": sorted(r[3])},
        empty="nothing is tagged",
    ).of(rows)


@app.command()
def tags(
    targets: TARGETS.arg = None,
    add: TagList = None,
    remove: TagList = None,
    set_: Annotated[
        str | None,
        typer.Option("--set", help="Exactly these tags, comma-separated; empty for none.", show_default=False),
    ] = None,
    folder: Annotated[bool, typer.Option("--folder", help="Read each target as a folder.")] = False,
    session: Annotated[bool, typer.Option("--session", help="Read each target as a session.")] = False,
    machine: Annotated[
        str | None,
        typer.Option(
            "--machine", help="Folders on this machine, as trust.yaml names it, as paths there; default: this one."
        ),
    ] = None,
) -> Shown | Changes:
    """The tags on folders and sessions: list them, or change one target's at a terminal, or change them with
    --add, --remove or --set."""
    if folder and session:
        raise typer.BadParameter("give --folder or --session, not both")
    kind = "folder" if folder else "session" if session else None
    changes = add is not None or remove is not None or set_ is not None
    if not targets and (not changes and not interactive() or OPTIONS.json):
        if changes:
            raise typer.BadParameter("say which folders or sessions to change")
        return _list()
    if set_ is not None and (add is not None or remove is not None):
        raise typer.BadParameter("give --set, or --add and --remove, not both")
    picked = (
        [select.target(t, machine, kind) for t in targets]
        if targets
        else [TARGETS.where(host=machine, many=False).get()]
    )
    if set_ is not None or not changes:
        if len(picked) > 1:
            raise typer.BadParameter("--set, and ticking at a terminal, change one folder or session at a time")
        now = _now(picked[0], machine)
        wanted = _tags(set_) if set_ is not None else frozenset(TICK.where(checked=now, none=True).get())
        done = Changes()
        done.one(str(picked[0]), Tags(picked[0], wanted - now, now - wanted, machine))
        return done
    return Changes().each(
        [(str(t), lambda t=t: Tags(t, _tags(add), _tags(remove), machine)) for t in picked],
        "Change the tags of {}?",
        "tagged",
    )
