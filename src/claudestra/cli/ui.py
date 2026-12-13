"""What every command shares in front of the user: the consoles, how a refusal is shown, formatting, the
pickers and confirmation (only at a terminal), shell completion, and the options several commands
take."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import questionary
import typer
from rich.console import Console
from rich.text import Text

from ..claude_fs import BUSY
from ..errors import Refused
from ..model import SessionRecord
from ..trust import tilde
from ..vocabulary import Kind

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
    file=None if _tty else _Trimmed(),
)
err = Console(stderr=True, highlight=False, markup=False, soft_wrap=True)


def interactive() -> bool:
    """A person at a terminal. A Claude session's commands have none, so Claude sessions are never prompted."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def fail(msg: str, code: int = 1) -> typer.Exit:
    """Say why, on standard error, and the exit to raise; under --json, as {"error": …}."""
    if OPTIONS.json:
        print(json.dumps({"error": msg}), file=sys.stderr)
    else:
        err.print(Text(msg, style="bold red"))
    return typer.Exit(code)


def refused(e: Refused) -> typer.Exit:
    return fail(f"refused: {e}")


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


def outcome(line: str) -> Text:
    """A runner's one-line report, coloured by its first word."""
    word = line.split(maxsplit=1)[0] if line.strip() else ""
    colours = {"started": "green", "stopped": "green", "running": "cyan", "cleared": "yellow", "exited": "yellow"}
    return Text(line, style=colours.get(word, "dim" if word.startswith("would") or word == "not" else ""))


def lines(items: list[str], style: str = "") -> None:
    for line in items:
        out.print(Text(line, style=style))


# --- pickers and confirmation -------------------------------------------------------------------------


def go_ahead(yes: bool, dry: bool, show=None, prompt: str = "Go ahead?", console: Console | None = None):
    """An action's go_ahead (actions/base.py) for what runs outside a command's own changes, such as setup's steps
    and the offers made at the user's terminal: print its plan, stop there for a dry run, and ask at a terminal.
    `show` turns a plan line into what is printed, on `console` (standard output unless given). A command's own
    changes go through output.Changes."""
    to = console or out

    def decide(plan: list[str]) -> bool:
        for line in plan:
            to.print(show(line) if show else Text(line))
        if dry:
            to.print(Text("dry run; nothing changed", style="dim"))
            return False
        if not yes and interactive() and not questionary.confirm(prompt, default=False).ask():
            raise fail("nothing changed")
        return True

    return decide


# --- options several commands take -----------------------------------------------------------------------


@dataclass
class Options:
    """The global options, as given before the command or after it."""

    json: bool = False
    yes: bool = False
    dry: bool = False


OPTIONS = Options()


def text_only(command):
    """Mark a command with no JSON form (attach, setup, …): --json is refused for it, rather than ignored."""
    command.text_only = True
    return command


def _given(name: str):
    def callback(ctx, param, value: bool) -> None:
        if value and name == "json" and getattr(ctx.command.callback, "text_only", False):
            raise typer.BadParameter(f"{ctx.command_path} has no JSON form; leave out --json")
        setattr(OPTIONS, name, getattr(OPTIONS, name) or value)

    return callback


def global_options() -> list:
    """--json, --yes and --dry-run as a command takes them after its name, hidden from its help since `claudestra
    -h` lists them once; each only adds to what was given before the command."""
    from typer.core import TyperOption

    return [
        TyperOption(
            param_decls=[*flags, f"global_{name}"],
            is_flag=True,
            hidden=True,
            expose_value=False,
            callback=_given(name),
        )
        for name, flags in (("json", ["--json"]), ("yes", ["--yes", "-y"]), ("dry", ["--dry-run", "-n"]))
    ]


Socket = Annotated[str | None, typer.Option(hidden=True, help="A tmux socket other than the default (tests).")]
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


def claude_to_run(caller_kind: Kind, override: str | None, socket: str | None) -> str:
    """The claude to run: --claude from the user or the login unit, a test stand-in on a test socket, or PATH's."""
    if override:
        if caller_kind not in (Kind.HUMAN, Kind.LOGIN):
            raise fail("refused: --claude is honoured for the user and the login unit only")
        return override
    if test := os.environ.get("CAM_CLAUDE"):
        if not socket:
            raise fail("refused: CAM_CLAUDE is honoured only with --socket (a test tmux server)")
        return test
    if exe := shutil.which("claude"):
        return exe
    raise fail("claude is not on PATH; give its path with --claude")
