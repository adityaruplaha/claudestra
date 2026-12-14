"""How the commands that list things show them: a table at a terminal, or JSON with --json, from the same rows.
A command declares a `Listing` (its columns, and the record each row becomes in JSON) and hands it the rows;
the cells that recur across lists (a session's ID, a scope, a machine, a staffer's tags) are made here, so that
they read and are coloured the same in every list, and in the pickers `select` shows, which use the same
cells. No list command builds a table of its own."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from rich.table import Table
from rich.text import Text

from ..schema import Manifest, OpenItem
from ..versions import version_key
from ..vocabulary import ItemState, Scope
from .output import Shown

Cell = str | Text


@dataclass
class Column[R]:
    """One column: its header, the cell a row gives it, and the column's own style."""

    header: str
    cell: Callable[[R], Cell]
    style: str = ""
    wrap: bool = False  # only the last, longest columns wrap; the rest keep to one line


@dataclass
class Listing[R]:
    """A list one command returns: `columns` at a terminal, and `record` for each row with --json."""

    columns: list[Column[R]]
    record: Callable[[R], dict[str, Any]]
    title: str | None = None
    empty: str | None = None  # said, in place of an empty table, when there are no rows

    def of(self, rows: Iterable[R], more: Iterable[tuple[tuple[Cell, ...], dict]] = ()) -> Shown:
        """The rows, as a command returns them. `more` are rows of another kind, each as its cells and its JSON
        record, made by the command (as for runs with no transcript yet), shown after the rest."""
        rows, more = list(rows), list(more)
        record = [self.record(r) for r in rows] + [rec for _, rec in more]
        if not rows and not more and self.empty:
            return Shown(record, [Text(self.empty, style="green")])
        t = Table(title=self.title, title_justify="left", box=None, header_style="bold", pad_edge=False)
        for col in self.columns:
            t.add_column(col.header, style=col.style or None, no_wrap=not col.wrap)
        for r in rows:
            t.add_row(*(col.cell(r) for col in self.columns))
        for cells, _ in more:
            t.add_row(*cells)
        return Shown(record, [t])


# --- the cells that recur ------------------------------------------------------------------------------


def short_id(sid: str) -> Text:
    return Text(sid[:8], style="cyan")


def name(text: str | None) -> Text:
    return Text(text or "-", style="bold")


def scope(sc: Scope | None) -> Text:
    """A scope: a device scope stands out more than a folder one; a specialist has none."""
    return Text(sc or "-", style={Scope.DEVICE: "bold magenta", Scope.FOLDER: "magenta"}.get(sc, "dim"))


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
    from ..ops import claude_version as cv

    versions = sorted({r.version for r in runs if r.version}, key=version_key)
    if not versions:
        return Text("-", style="dim")
    if cv.outdated(runs, newest):
        return Text(f"{', '.join(versions)} outdated", style="red")
    return Text(", ".join(versions))


def running_version(runs, newest: str | None) -> dict:
    """The same, for JSON: the version each run reports, and whether any is older than `newest`."""
    from ..ops import claude_version as cv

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


# --- the same rows, for a picker ------------------------------------------------------------------------


def _ptk_style(style) -> str:
    """A rich style as prompt_toolkit writes it, for the few styles the lists use."""
    if style is None:
        return ""
    parts = ["bold"] if style.bold else []
    if style.dim:
        parts.append("fg:ansibrightblack")
    elif style.color is not None and style.color.name:
        parts.append("fg:ansi" + style.color.name.replace("_", ""))
    return " ".join(parts)


def _tokens(cell: Cell, width: int) -> list[tuple[str, str]]:
    """One cell as prompt_toolkit tokens, padded to `width`: each run of characters with one style."""
    from rich.console import Console

    t = (cell if isinstance(cell, Text) else Text(cell)).copy()
    t.truncate(width, pad=True)
    console = Console(color_system="standard")
    tokens: list[tuple[str, str]] = []
    for i, ch in enumerate(t.plain):
        style = _ptk_style(t.get_style_at_offset(console, i))
        if tokens and tokens[-1][0] == style:
            tokens[-1] = (style, tokens[-1][1] + ch)
        else:
            tokens.append((style, ch))
    return tokens


def _len(cell: Cell) -> int:
    return cell.cell_len if isinstance(cell, Text) else Text(cell).cell_len


def aligned(headers: tuple[str, ...], rows: list[tuple[Cell, ...]]) -> tuple[str, list[list[tuple[str, str]]]]:
    """A picker's rows as a table: the header line, and each row as prompt_toolkit tokens, in columns as wide as
    their widest cell, coloured as the lists colour them. The last column is not padded."""
    n = max([len(headers), *(len(r) for r in rows)])
    widths = [
        max([len(headers[i]) if i < len(headers) else 0, *(_len(r[i]) for r in rows if i < len(r))]) for i in range(n)
    ]
    lines = []
    for r in rows:
        toks: list[tuple[str, str]] = []
        for i, cell in enumerate(r):
            toks += ([("", "  ")] if i else []) + _tokens(cell, widths[i] if i < len(r) - 1 else _len(cell))
        lines.append(toks)
    header = "  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=False)).rstrip()
    return header, lines


def plain(cells: tuple[Cell, ...]) -> str:
    """A row as plain text, for shell completion."""
    return "  ".join(c.plain if isinstance(c, Text) else c for c in cells)


# --- trash entries ---------------------------------------------------------------------------------------


def trashed_at(manifest: Manifest | None) -> Text:
    from ..ops import trash as trash_ops

    return dim(trash_ops.removed_at(manifest))


def trash_reason(manifest: Manifest | None) -> Text:
    """Why the entry is there, when something other than `trash add` put it there, as `trash_ops.why` says."""
    from ..ops import trash as trash_ops

    reason = trash_ops.why(manifest)
    return Text(reason, style="blue") if reason else dim(None)


# --- open items -------------------------------------------------------------------------------------


def item_id(ulid: str) -> Text:
    """An item's ULID as tables show it: its last characters, since its first are the time it was made."""
    from ..ops.open_items import SHORT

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
    one here (his ruling, 2026-10-18); `lives on` says where it lives."""
    from ..trust import tilde

    return tilde(sf.folder, c.fs.home) if sf.folder is not None else ""


def folder_there(c, sf) -> Cell:
    """A staffer's folder on the one other machine it lives on, dimmed, as its staff file writes it (~ is that
    machine's home), for `list-missing`, whose column says it is the folder there."""
    on = lives_on(c, sf)
    there = [f for h, f in sf.folders.items() if len(on) == 1 and str(h) == on[0]]
    return dim(there[0] if there else None)
