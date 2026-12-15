"""How the commands that list things show them: a table at a terminal, or JSON with --json, from the same rows.
A command declares a `Listing` (its columns, and the record each row becomes in JSON) and hands it the rows;
the cells that recur across lists (a session's ID, a scope, a machine, a staffer's tags) are made here, so that
they read and are coloured the same in every list, and in the pickers `select` shows, which use the same
cells. No list command builds a table of its own."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from ..actions.permissions import CaseRule
from ..actions.tags_list import Tagged
from ..model import SessionRecord
from ..ops import claude_version as cv
from ..ops import trash as trash_ops
from ..ops.open_items import SHORT
from ..schema import Manifest, OpenItem
from ..trust import MachineConf, StaffFile, tilde
from ..versions import version_key
from ..vocabulary import Awaited, ItemState, RuleName, Scope, TagTarget
from .output import Shown
from .ui import Cell, label, state_text, when
from .ui import where as session_where


@dataclass
class Column[R]:
    """One column: its header, the cell a row gives it, and the column's own style."""

    header: str
    cell: Callable[[R], Cell]
    style: str = ""
    wrap: bool = False  # only the last, longest columns wrap; the rest keep to one line
    fold: bool = False  # a wrapped cell breaks a word too long for the column, where it would cut it short
    centred: bool = False


@dataclass
class Listing[R]:
    """A list one command returns: `columns` at a terminal, and `record` for each row with --json."""

    columns: list[Column[R]]
    record: Callable[[R], dict[str, Any]]
    title: str | None = None
    empty: str | None = None  # said, in place of an empty table, when there are no rows
    headed: bool = True  # whether the columns' headers are shown

    def table(self, rows: Iterable[R], more: Iterable[tuple[Cell, ...]] = ()) -> Table:
        """The rows as the table a terminal shows, with `more` rows given as their cells after them."""
        t = Table(
            title=self.title,
            title_justify="left",
            box=None,
            header_style="bold",
            pad_edge=False,
            show_header=self.headed,
        )
        for col in self.columns:
            t.add_column(
                col.header,
                style=col.style or None,
                no_wrap=not col.wrap,
                overflow="fold" if col.fold else "ellipsis",
                justify="center" if col.centred else "left",
            )
        for r in rows:
            t.add_row(*(col.cell(r) for col in self.columns))
        for cells in more:
            t.add_row(*cells)
        return t

    def of(self, rows: Iterable[R], more: Iterable[tuple[tuple[Cell, ...], dict]] = (), status: int = 0) -> Shown:
        """The rows, as a command returns them, ending with `status`. `more` are rows of another kind, each as
        its cells and its JSON record, made by the command (as for runs with no transcript yet), shown after the
        rest."""
        rows, more = list(rows), list(more)
        record = [self.record(r) for r in rows] + [rec for _, rec in more]
        if not rows and not more and self.empty:
            return Shown(record, [Text(self.empty, style="green")], status)
        return Shown(record, [self.table(rows, [cells for cells, _ in more])], status)


def tree[R](
    root: Text,
    rows: Iterable[R],
    key: Callable[[R], str],
    parent: Callable[[R], str | None],
    label: Callable[[R, bool], Text],
) -> Tree:
    """The rows as a tree a terminal shows, each under its parent: `parent` gives the parent's key, None for the
    root, and a row whose parent is not among the rows goes under the root. Parents are placed before their
    children; `label` is told whether the row went under its own parent."""
    shown = Tree(root)
    nodes: dict[str | None, Tree] = {None: shown}
    pending = list(rows)
    while pending:
        placed = [r for r in pending if parent(r) in nodes] or pending  # what is left goes under the root
        for r in placed:
            nodes[key(r)] = nodes.get(parent(r), shown).add(label(r, parent(r) in nodes))
        pending = [r for r in pending if r not in placed]
    return shown


def fields(rows: Iterable[tuple[str, Cell]]) -> Table:
    """One thing in full, as a terminal shows it: a line for each field, its name and then its value."""
    t = Table.grid(padding=(0, 2))
    t.add_column(style="bold", no_wrap=True)
    t.add_column(overflow="fold")
    for name, value in rows:
        t.add_row(name, value)
    return t


# --- the cells that recur ------------------------------------------------------------------------------


def short_id(sid: str) -> Text:
    return Text(sid[:8], style="cyan")


def name(text: str | None) -> Text:
    return Text(text or "-", style="bold")


def scope(sc: Scope | None) -> Text:
    """A scope: a device scope stands out more than a folder one; a specialist has none."""
    styles = {Scope.DEVICE: "bold magenta", Scope.FOLDER: "magenta"}
    return Text(sc or "-", style=styles[sc] if sc else "dim")


def machine(host: str, here: str) -> Text:
    """A machine's name: this one in green, another in blue."""
    return Text(host, style="green" if host.lower() == here.lower() else "blue")


def machines(hosts: list[str], here: str) -> Text:
    if not hosts:
        return Text("-", style="dim")
    t = Text()
    for i, h in enumerate(hosts):
        t.append(" or " if i else "", style="dim")
        t.append_text(machine(h, here))
    return t


def ago(iso: str | None, now: dt.datetime | None = None) -> Text:
    """How long ago an ISO 8601 time was, in its largest unit: 40s, 12m, 5h, 3d."""
    try:
        then = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso else None
    except ValueError:
        then = None
    if then is None:
        return Text("-", style="dim")
    secs = max(0, int(((now or dt.datetime.now(dt.UTC)) - then).total_seconds()))
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= n:
            return Text(f"{secs // n}{unit}")
    return Text(f"{secs}s")


def amount(n: int | None, unit: str = "") -> Text:
    """A count or a size, short: 950, 12K, 185K, 203M, 2.1G."""
    if n is None:
        return Text("-", style="dim")
    for suffix, step in (("G", 10**9), ("M", 10**6), ("K", 10**3)):
        if n >= step:
            v = n / step
            return Text(f"{v:.1f}{suffix}{unit}" if v < 10 else f"{v:.0f}{suffix}{unit}")
    return Text(f"{n}{unit}")


def claude_version(runs, newest: str | None) -> Text:
    """The Claude Code version a running session runs, in red with `outdated` where a start would run a newer one;
    a dash for a stopped one."""
    versions = sorted({r.version for r in runs if r.version}, key=version_key)
    if not versions:
        return Text("-", style="dim")
    if cv.outdated(runs, newest):
        return Text(f"{', '.join(versions)} outdated", style="red")
    return Text(", ".join(versions))


def running_version(runs, newest: str | None) -> dict:
    """The same, for JSON: the version each run reports, and whether any is older than `newest`."""
    return {"claude_versions": sorted({r.version for r in runs if r.version}), "outdated": cv.outdated(runs, newest)}


def dim(text: str | None) -> Text:
    return Text(text or "-", style="dim")


def tag_set(tags) -> Text:
    """Tags a folder or a session carries itself, as the tag lists and pickers show them."""
    return Text(" ".join(sorted(tags)), style="yellow") if tags else dim(None)


def tags(c, sid: str, s=None) -> Text:
    """What else is true of a session: its scope, whether it starts at login, its tags, is on the staff."""
    t = Text()
    sc = c.trust.scope(sid)
    for text, style in (
        (f"{sc} scope" if sc else None, "magenta"),
        ("autostart" if sid in c.trust.autostart(c.machine.hostname) else None, "blue"),
        (
            " ".join(sorted(c.trust.tags(s.folder if s else None, s.homes[0] if s and s.homes else None, sid))) or None,
            "yellow",
        ),
        ("staff" if c.trust.staff_file(sid) else None, "cyan"),
    ):
        if text:
            t.append(("  " if t else "") + text, style=style)
    return t


def rule(name: RuleName, case: CaseRule | None) -> Text:
    """A who-may-do-what rule: a command by its words; a case of it, indented under it, by its name and what it
    covers."""
    named = rule_name(name, case)
    return named + Text(f"  {case.about}", style="dim") if case else named


def rule_name(name: RuleName, case: CaseRule | None) -> Text:
    """A rule by its name alone, for a table that says elsewhere what a case covers: a command by its words; a case
    of it, indented under it, by its name."""
    if case is None:
        return Text(name.command, style="bold")
    return Text.assemble("  ", (str(case.case), "bold"))


# --- the same rows, for shell completion ----------------------------------------------------------------


def plain(cells: tuple[Cell, ...]) -> str:
    """A row as plain text, for shell completion."""
    return "  ".join(c.plain if isinstance(c, Text) else c for c in cells)


# --- trash entries ---------------------------------------------------------------------------------------


def trashed_at(manifest: Manifest | None) -> Text:
    return dim(trash_ops.removed_at(manifest))


def trash_reason(manifest: Manifest | None) -> Text:
    """Why the entry is there, when something other than `trash add` put it there, as `trash_ops.why` says."""
    reason = trash_ops.why(manifest)
    return Text(reason, style="blue") if reason else dim(None)


# --- open items -------------------------------------------------------------------------------------


def item_id(ulid: str) -> Text:
    """An item's ULID as tables show it: its last characters, since its first are the time it was made."""
    return Text(ulid[-SHORT:], style="cyan")


def item_state(item: OpenItem) -> Text:
    styles = {ItemState.OPEN: "green", ItemState.WAITING: "yellow", ItemState.BLOCKED: "red"}
    return Text(item.state, style=styles[item.state])


def staffer_name(c, sid: str | None) -> Text:
    """The staffer a session ID stands for now (across a rotate), by name; or the value itself, dimmed."""
    if not sid:
        return dim(None)
    sf = c.trust.staffer_now(sid)
    return name(sf.name) if sf else dim(sid if len(sid) < 36 else sid[:8])


# --- staffers ---------------------------------------------------------------------------------------------


def lives_on(c, sf) -> list[str]:
    """The machine a staffer lives on: this one, if its transcript is here; else the others its staff file names."""
    if sf.session in c.model.sessions:
        return [c.machine.hostname]
    return [str(h) for h in sf.folders if str(h).lower() != c.machine.hostname.lower()]


def lost(c, sf) -> bool:
    """Whether the staffer's conversation is gone (model.lost_staffer)."""
    return any(f.session == sf.session for f in c.model.lost_staff)


def where(c, sf) -> Text:
    """The `lives on` cell: the machines it lives on, or "gone" in red where its conversation is gone."""
    return Text("gone", style="red") if lost(c, sf) else machines(lives_on(c, sf), c.machine.hostname)


def local_folder(c, sf) -> Cell:
    """A staffer's folder on this machine, or nothing: never its folder on another machine, which would read as
    one here; `lives on` says where it lives."""
    return tilde(sf.folder, c.fs.home) if sf.folder is not None else ""


def folder_there(c, sf) -> Cell:
    """A staffer's folder on the one other machine it lives on, dimmed, as its staff file writes it (~ is that
    machine's home), for `list-missing`, whose column says it is the folder there."""
    on = lives_on(c, sf)
    there = [f for h, f in sf.folders.items() if len(on) == 1 and str(h) == on[0]]
    return dim(there[0] if there else None)


# --- the columns of each kind of thing, which its list and its picker (select.py) share -----------------


def waiting_on(c, value: str | None) -> Text:
    """What an open item waits on: a word for no one on the staff (`Awaited`), or a staffer's name."""
    return Text(value, style="magenta") if value and value in Awaited else staffer_name(c, value)


def picked[R](columns: list[Column[R]], headers: tuple[str, ...], row: R) -> tuple[Cell, ...]:
    """The cells of `row` under `headers`: the columns of its list that a picker shows."""
    by_header = {col.header: col for col in columns}
    return tuple(by_header[h].cell(row) for h in headers)


def compacted(m) -> Text:
    """How many times a session was compacted, and how long ago the last was: `3, 5h ago`."""
    if m is None:
        return Text("-", style="dim")
    if not m.compactions:
        return Text("0", style="dim")
    return Text(f"{m.compactions}, {ago(m.last_compaction).plain} ago")


def session_columns(
    c, newest: str | None = None, metrics: Callable[[SessionRecord], Any] = lambda s: None
) -> list[Column[SessionRecord]]:
    """A session's columns: `newest` is the Claude Code a start would run, and `metrics` gives what
    `ops.metrics` read of a session, where it was read."""
    m = metrics
    return [
        Column("session", lambda s: short_id(s.session_id)),
        Column("name", lambda s: name(label(s))),
        Column("state", state_text),
        Column("claude", lambda s: claude_version(s.runs, newest)),
        Column("folder", lambda s: session_where(s, c.fs.home)),
        Column("size", lambda s: amount(m(s) and m(s).size_bytes, "B")),
        Column("context", lambda s: amount(m(s) and m(s).context_tokens)),
        Column("compacted", lambda s: compacted(m(s))),
        Column("age", lambda s: ago(m(s) and m(s).started)),
        Column("last active", lambda s: when(s.mtime), style="dim"),
        Column("", lambda s: tags(c, s.session_id, s)),
    ]


def staffer_columns(c) -> list[Column[StaffFile]]:
    """A staffer's columns; its session is marked where a rotation waits for its next start."""

    def session_cell(sf: StaffFile) -> Text:
        cell = short_id(sf.session)
        return cell + Text("  rotation pending", style="yellow") if sf.pending_rotation else cell

    return [
        Column("name", lambda sf: name(sf.name)),
        Column("session", session_cell),
        Column("scope", lambda sf: scope(c.trust.scope(sf.session))),
        Column("lives on", lambda sf: where(c, sf)),
        Column("folder here", lambda sf: local_folder(c, sf), wrap=True),
    ]


TRASH_COLUMNS: list[Column[tuple[Path, Manifest | None]]] = [
    Column("entry", lambda em: Text(em[0].name, style="cyan")),
    Column("title", lambda em: (em[1].title or "-") if em[1] else Text("(no manifest)", style="red")),
    Column("trashed", lambda em: trashed_at(em[1])),
    Column("reason", lambda em: trash_reason(em[1])),
]


def item_columns(c, owners: bool = True) -> list[Column[tuple[str, OpenItem]]]:
    """An open item's columns, as (its manager, the item); with `owners`, the manager's among them."""
    return [
        Column("item", lambda p: item_id(p[1].id)),
        *([Column("manager", lambda p: staffer_name(c, p[0]))] if owners else []),
        Column("title", lambda p: p[1].title),
        Column("state", lambda p: item_state(p[1])),
        Column("waiting on", lambda p: waiting_on(c, p[1].waiting_on)),
        Column("held by", lambda p: staffer_name(c, p[1].held_by)),
        Column("where", lambda p: dim(p[1].where or None), wrap=True),
    ]


def machine_columns(here: str) -> list[Column[MachineConf]]:
    """A machine's columns, `here` being this one."""
    return [
        Column(
            "machine",
            lambda m: (
                machine(m.hostname, here)
                + (Text(" (this one)", style="dim") if m.hostname.lower() == here.lower() else Text(""))
            ),
        ),
        Column("home", lambda m: str(m.home)),
        Column("ssh", lambda m: dim(m.ssh) if not m.ssh else m.ssh),
        Column("autostart", lambda m: str(len(m.autostart))),
    ]


TAGGED_COLUMNS: list[Column[Tagged]] = [
    Column("", lambda r: dim(r.kind)),
    Column("session", lambda r: short_id(r.target) if r.kind == TagTarget.SESSION else ""),
    Column("folder or name", lambda r: name(r.target if r.kind == TagTarget.FOLDER else r.beside)),
    Column("machine", lambda r: r.beside if r.kind == TagTarget.FOLDER else ""),
    Column("tags", lambda r: tag_set(r.tags)),
]
