"""`claudestra trash`: list it, move sessions to it, restore them, and purge entries for good. Each change performs
an action (actions/), which plans, shows the plan, asks at a terminal, and then, inside claudestra's lock, plans
again from a fresh read of the disk and refuses if anything changed while the user was deciding."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..actions.trash_add import Trash
from ..actions.trash_list import TrashList
from ..actions.trash_purge import Purge
from ..actions.trash_restore import Restore
from ..context import Context
from ..ops import trash as trash_ops
from ..schema import Manifest
from . import listing, select
from .base import trash_app
from .output import Changes, Shown

TRASHABLE = select.Sessions(
    staff=False, running=False, here=True, many=True, help="Sessions off the staff and stopped; picked at a terminal."
)


ENTRY = select.TrashEntries()


PURGEABLE = select.TrashEntries(
    many=True, help="Trash entries, or 8+ characters of their session IDs; ticked at a terminal unless filtered."
)


@trash_app.command("list")
def trash_list(ctx: typer.Context) -> Shown:
    """The trash: each entry, the title of the session in it, when it was trashed, and why, for a copy a send or a
    fetch left behind."""
    return listing.Listing[tuple[Path, Manifest | None]](
        [
            listing.Column("entry", lambda em: Text(em[0].name, style="cyan")),
            listing.Column("title", lambda em: (em[1].title or "-") if em[1] else Text("(no manifest)", style="red")),
            listing.Column("trashed", lambda em: listing.trashed_at(em[1])),
            listing.Column("reason", lambda em: listing.trash_reason(em[1])),
        ],
        lambda em: {"entry": em[0].name, "manifest": em[1].model_dump(mode="json", by_alias=True) if em[1] else None},
    ).of(TrashList().perform())


@trash_app.command("add")
def trash(
    ctx: typer.Context,
    sessions: Annotated[list[str] | None, TRASHABLE.argument] = None,
    recent_minutes: Annotated[float, typer.Option(help="Refuse a session written this recently.")] = 10.0,
) -> Changes:
    """Move sessions to the trash, every store with them."""
    c: Context = ctx.obj
    picked = TRASHABLE.get(sessions)
    return Changes().each(
        [(c.name_of(s.id) or s.id, lambda s=s: Trash(s, recent_minutes=recent_minutes)) for s in picked],
        "Trash {}? `claudestra trash restore` puts each back.",
        "trashed",
    )


@trash_app.command()
def restore(
    ctx: typer.Context,
    entry: Annotated[str | None, ENTRY.argument] = None,
) -> Changes:
    """Put a trashed session back where it came from."""
    name = ENTRY.get(entry)
    changes = Changes()
    changes.one(name, Restore(name), style="green")
    return changes


@trash_app.command()
def purge(
    ctx: typer.Context,
    entries: Annotated[list[str] | None, PURGEABLE.argument] = None,
    older_than: Annotated[
        float | None,
        typer.Option("--older-than", metavar="DAYS", help="Only entries trashed more than DAYS ago, at least 1."),
    ] = None,
    moved: Annotated[
        bool,
        typer.Option(
            "--moved", help="Only the copies left behind when the session moved to another machine, by send or fetch."
        ),
    ] = False,
    moved_to: Annotated[
        list[str] | None,
        typer.Option(
            "--moved-to",
            metavar="HOST",
            help="Only those copies whose session moved to HOST, as trust.yaml names it; repeatable.",
        ),
    ] = None,
    rotated: Annotated[
        bool, typer.Option("--rotated", help="Only a staffer's old sessions, trashed when it was rotated.")
    ] = False,
) -> Changes:
    """Delete trash entries permanently (the user only): the ones named, or every one the filters pass, which
    combine. With neither, they are ticked from the trash at a terminal."""
    choice = trash_ops.Choice(tuple(entries or ()), older_than, moved, tuple(moved_to or ()), rotated)
    if not choice.names and not choice.filtered:
        choice.names = tuple(PURGEABLE.get(None))
    changes = Changes()
    if choice.names and not choice.filtered:  # each entry named is purged on its own
        return changes.each(
            [(n, lambda n=n: Purge(trash_ops.Choice((n,)))) for n in choice.names], "Delete {} for good?", "deleted"
        )
    action = Purge(choice)
    changes.one(
        "the trash",
        action,
        style="red",
        confirm=lambda: bool(action.doomed) and changes.confirm("Delete these for good?"),
    )
    if not action.doomed:
        changes.say(Text("nothing in the trash passes those filters"))
    return changes
