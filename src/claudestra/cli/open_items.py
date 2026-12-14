"""`claudestra open-items`: a manager's open items. Reading them is anyone's; a manager changes its own, and the
user anyone's (actions/open_items_*.py)."""

from __future__ import annotations

import datetime as _dt
from typing import Annotated

import typer
from rich.text import Text

from ..actions.open_items_add import OpenItemAdd
from ..actions.open_items_delete import OpenItemDelete
from ..actions.open_items_get import OpenItemGet
from ..actions.open_items_list import OpenItemsList
from ..actions.open_items_reassign import OpenItemReassign
from ..actions.open_items_search import OpenItemsSearch
from ..actions.open_items_update import OpenItemUpdate
from ..context import Context
from ..ops import open_items as items_ops
from ..schema import OpenItem
from ..session import Session
from ..vocabulary import Awaited, Kind
from . import listing, select
from .base import open_items_app
from .output import Changes, Shown

ITEM = select.OpenItems()
PROJECT = select.Projects()
MANAGER = select.Staffers(scoped=True, message="Whose project?", help="The manager it goes to; picked at a terminal.")
TARGET = select.Staffers(message="To whom?", help="A manager, or a specialist; picked at a terminal.")
TITLE = select.FreeText("Title:", "a title")

All = Annotated[bool, typer.Option("--all", help="Every manager's open items, on every machine.")]
State = Annotated[str | None, typer.Option("--state", help="open, waiting or blocked.")]
WaitingOn = Annotated[str | None, typer.Option("--waiting-on", help="user, upstream, a staffer's name, or none.")]
Where = Annotated[str | None, typer.Option("--where", help="Where the project tracks it in detail.")]
Description = Annotated[str | None, typer.Option("--description", help="A short description.")]


def _rows(c, found: list[tuple[str, OpenItem]], owners: bool, empty: str) -> Shown:
    columns: list[listing.Column[tuple[str, OpenItem]]] = [
        listing.Column("item", lambda p: listing.item_id(p[1].id)),
        *([listing.Column("manager", lambda p: listing.staffer_name(c, p[0]))] if owners else []),
        listing.Column("title", lambda p: p[1].title),
        listing.Column("state", lambda p: listing.item_state(p[1])),
        listing.Column("waiting on", lambda p: _wait(c, p[1].waiting_on)),
        listing.Column("held by", lambda p: listing.staffer_name(c, p[1].held_by)),
        listing.Column("where", lambda p: listing.dim(p[1].where or None), wrap=True),
    ]
    return listing.Listing(columns, lambda p: {"manager": p[0], **_record(p[1])}, empty=empty).of(found)


def _record(item: OpenItem) -> dict:
    """An item as JSON shows it: the fields it has."""
    return item.model_dump(mode="json")


def _wait(c, value: str | None) -> Text:
    return Text(value, style="magenta") if value and value in Awaited else listing.staffer_name(c, value)


def _whose(c: Context, session: str | None, everything: bool) -> tuple[str | None, bool]:
    """The staffer given, or the caller's own project; the user, giving none at a terminal, picks one or all."""
    if everything or session is not None:
        return (None if everything else PROJECT.get(session)), everything or session == "all"
    if c.subject.kind == Kind.HUMAN:
        picked = PROJECT.get(None)
        return (None, True) if picked == "all" else (picked, False)
    return None, False


@open_items_app.command("list")
def list_(
    ctx: typer.Context,
    session: Annotated[str | None, PROJECT.argument] = None,
    everything: All = False,
    waiting_on: WaitingOn = None,
) -> Shown:
    """The open items of a project: a manager's own, or those a specialist holds; with none, the caller's; --all for every manager's."""
    c: Context = ctx.obj
    sid, everything = _whose(c, session, everything)
    found = OpenItemsList(sid, everything, waiting_on).perform()
    return _rows(c, found, owners=everything or c.subject.kind == Kind.HUMAN, empty="no open items")


@open_items_app.command()
def search(
    ctx: typer.Context,
    text: Annotated[str, typer.Argument(help="Text in the title, description or where, in any case.")],
    session: Annotated[str | None, PROJECT.argument] = None,
    everything: All = False,
) -> Shown:
    """The open items in a project whose title, description or where holds the text; --all for every manager's."""
    c: Context = ctx.obj
    sid, everything = _whose(c, session, everything)
    found = OpenItemsSearch(text, sid, everything).perform()
    return _rows(c, found, owners=True, empty=f"no open item holds {text!r}")


@open_items_app.command()
def get(ctx: typer.Context, item: Annotated[str | None, ITEM.argument] = None) -> Shown:
    """One open item in full: its manager, when it was made, and every field."""
    c: Context = ctx.obj
    owner, i = OpenItemGet(ITEM.get(item)).perform()
    made = _dt.datetime.fromtimestamp(items_ops.made_at(i.id)).astimezone().isoformat(timespec="seconds")
    rows = [
        ("item", i.id),
        ("manager", listing.staffer_name(c, owner)),
        ("made", made),
        ("title", i.title),
        ("description", i.description or "-"),
        ("state", listing.item_state(i)),
        ("waiting on", _wait(c, i.waiting_on)),
        ("held by", listing.staffer_name(c, i.held_by)),
        ("where", i.where or "-"),
    ]
    return Shown(
        {"manager": owner, "made": made, **_record(i)},
        [Text(f"{k:<12}", style="bold") + (v if isinstance(v, Text) else Text(str(v))) for k, v in rows],
    )


@open_items_app.command()
def add(
    ctx: typer.Context,
    title: Annotated[str | None, typer.Argument(help="What is open, in a line; asked for at a terminal.")] = None,
    manager: Annotated[
        str | None, typer.Option("--manager", help="The manager whose project it is; the caller, for a manager.")
    ] = None,
    description: Description = None,
    state: State = None,
    waiting_on: WaitingOn = None,
    held_by: Annotated[str | None, typer.Option("--held-by", help="The specialist in the project holding it.")] = None,
    where: Where = None,
) -> Changes:
    """Add an open item to a manager's project (the manager's own, or the user's)."""
    c: Context = ctx.obj
    owner = MANAGER.get(manager) if manager or c.subject.session is None else c.subject.session
    fields = {
        "title": TITLE.get(title),
        "description": description,
        "state": state,
        "waiting_on": waiting_on,
        "held_by": held_by,
        "where": where,
    }
    changes = Changes()
    changes.one(fields["title"], OpenItemAdd(Session(owner), fields=fields), said=lambda ulid: f"added {ulid}")
    return changes


@open_items_app.command()
def update(
    ctx: typer.Context,
    item: Annotated[str | None, ITEM.argument] = None,
    title: Annotated[str | None, typer.Option("--title", help="A new title.")] = None,
    description: Description = None,
    state: State = None,
    waiting_on: WaitingOn = None,
    where: Where = None,
) -> Changes:
    """Change an open item's title, description, state, what it waits on, or where it is tracked (its manager's, or the user's)."""
    changes = {"title": title, "description": description, "state": state, "waiting_on": waiting_on, "where": where}
    ulid = ITEM.get(item)
    done = Changes()
    done.one(ulid, OpenItemUpdate(ulid, fields=changes))
    return done


@open_items_app.command()
def delete(ctx: typer.Context, item: Annotated[str | None, ITEM.argument] = None) -> Changes:
    """Delete an open item once its manager has checked the work is done (its manager's, or the user's)."""
    ulid = ITEM.get(item)
    changes = Changes()
    changes.one(ulid, OpenItemDelete(ulid))
    return changes


@open_items_app.command()
def reassign(
    ctx: typer.Context,
    item: Annotated[str | None, ITEM.argument] = None,
    to: Annotated[str | None, TARGET.argument] = None,
) -> Changes:
    """Give an open item to a manager on this machine, or to a specialist, held by it in its manager's project (its manager's, or the user's)."""
    ulid = ITEM.get(item)
    changes = Changes()
    changes.one(ulid, OpenItemReassign(ulid, target=TARGET.get(to)))
    return changes
