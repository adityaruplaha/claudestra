"""What every command shares in front of the user: the consoles, how a refusal that ends a command is shown,
formatting, and the options several commands take."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import IO, Annotated, cast

import typer
from rich.console import Console
from rich.text import Text

from ..claude_fs import BUSY
from ..context import Context
from ..errors import Refused
from ..model import SessionRecord
from ..plan import Item
from ..trust import tilde
from ..vocabulary import Kind, Mark
from .state import Cli

Cell = str | Text  # what a table or a picker shows in one column of one row

_tty = sys.stdout.isatty()


# Colour drops itself off a terminal or under NO_COLOR. Off a terminal nothing wraps either, since
# Claude sessions read this output. Markup is off: names such as "[my-stack] manager" would
# otherwise be read as style tags.
class _Trimmed:
    """Standard output with each line's trailing spaces dropped: off a terminal a table pads every row to its
    widest, which a session reading the output only has to strip."""

    def __init__(self):
        self.pending = ""

    @property
    def stream(self):  # whatever standard output is now: a test captures it after this module is loaded
        return sys.stdout

    def write(self, text: str) -> int:
        lines = (self.pending + text).split("\n")
        self.pending = lines.pop()
        for line in lines:
            self.stream.write(line.rstrip() + "\n")
        return len(text)

    def flush(self) -> None:
        if self.pending:
            self.stream.write(self.pending.rstrip())
            self.pending = ""
        self.stream.flush()

    def isatty(self) -> bool:
        return False


out = Console(
    highlight=False,
    markup=False,
    soft_wrap=not _tty,
    width=None if _tty else 10_000,
    # rich asks a file only to be written to, flushed and asked whether it is a terminal.
    file=None if _tty else cast(IO[str], _Trimmed()),
)
err = Console(stderr=True, highlight=False, markup=False, soft_wrap=True)


def fail(msg: str, code: int = 1) -> typer.Exit:
    """Say why, on standard error, and the exit to raise; under --json, as {"error": …}."""
    if Cli.current().options.json:
        print(json.dumps({"error": msg}), file=sys.stderr)
    else:
        err.print(Text(msg, style="bold red"))
    return typer.Exit(code)


# --- formatting -----------------------------------------------------------------------------------


def when(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def state(s: SessionRecord) -> str:
    return s.state


def state_text(s: SessionRecord) -> Text:
    if not s.runs:
        return Text(state(s), style="dim")
    return Text(state(s), style="bold yellow" if any(r.status == BUSY for r in s.runs) else "green")


def where(s: SessionRecord, home: Path) -> str:
    return tilde(s.folder, home) if s.folder else f"slug {', '.join(s.homes)}"


def label(s: SessionRecord) -> str:
    return (s.staff_file.name if s.staff_file else s.name) or "-"


# How a line of a plan reads at a terminal, by what it says.
MARKS = {Mark.CHANGE: "", Mark.SAME: "dim", Mark.NOTE: "yellow"}


def plan_line(item: Item, style: str | None = None) -> Text:
    """A line of a plan as a terminal shows it: in the style of its mark, or in the one given."""
    return Text(item.text, style=MARKS[item.mark] if style is None else style)


def lines(items: list[str], style: str = "") -> None:
    for line in items:
        out.print(Text(line, style=style))


# --- options several commands take -----------------------------------------------------------------------


def text_only(command):
    """Mark a command with no JSON form (attach, setup, …): --json is refused for it, rather than ignored."""
    command.text_only = True
    return command


CopyMemory = Annotated[
    bool,
    typer.Option(
        "--copy-memory",
        help="Also copy the project's auto-memory, adding what the destination lacks, overwriting nothing.",
    ),
]
Force = Annotated[
    bool,
    typer.Option("--force", help="Stop a session at once, even in the middle of a turn, with no records turn first."),
]
CompactAtStop = Annotated[
    bool, typer.Option("--compact", help="Compact a running staffer after its records turn, before it stops.")
]
StopTimeout = Annotated[float, typer.Option(help="Seconds to wait for a records turn or a compaction.")]


ClaudePath = Annotated[
    str | None,
    typer.Option(
        "--claude",
        help="The claude to run, by exact path (the login unit records it); the user's or the login unit's only.",
    ),
]


def claude_to_run(caller_kind: Kind, override: str | None) -> str:
    """The claude the context starts sessions with: --claude from the user or the login unit, which the context
    holds from then on, or else PATH's."""
    c = Context.current()
    if override:
        if caller_kind not in (Kind.HUMAN, Kind.LOGIN):
            raise Refused("--claude is honoured for the user and the login unit only")
        c.claude = override
    if c.claude is None:
        raise fail("claude is not on PATH; give its path with --claude")
    return c.claude
