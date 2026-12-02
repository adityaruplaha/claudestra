"""What every command shares in front of the user: the consoles, how a refusal is shown, formatting, the
pickers and confirmation (only at a terminal), shell completion, and the options several commands
take."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import questionary
import typer
from rich.console import Console
from rich.text import Text

from ..caller import Refused
from ..model import SessionRecord
from ..trust import tilde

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
    return Text(state(s), style="bold yellow" if any(r.status == "busy" for r in s.runs) else "green")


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


def confirmed(yes: bool, dry: bool, prompt: str = "Go ahead?") -> None:
    """At a terminal, a change is confirmed first; -y, a dry run, or no terminal skip the question.

    It is asked before claudestra takes its lock, so a question left open never holds up another claudestra.
    """
    if yes or dry or not interactive():
        return
    if not questionary.confirm(prompt, default=False).ask():
        raise fail("nothing changed")


def go_ahead(yes: bool, dry: bool, show=None, prompt: str = "Go ahead?"):
    """An action's go_ahead (actions/base.py): print its plan, stop there for a dry run, and ask at a
    terminal. `show` turns a plan line into what is printed."""

    def decide(plan: list[str]) -> bool:
        for line in plan:
            out.print(show(line) if show else Text(line))
        if dry:
            out.print(Text("dry run; nothing changed", style="dim"))
            return False
        confirmed(yes, dry, prompt)
        return True

    return decide


def each(actions: list[tuple[str, Callable[[], Any]]], yes: bool, dry: bool, prompt: str, done: str) -> None:
    """The same action on several things, each an action of its own (docs/design.md §2): every plan is shown
    first, with the refusals; one question covers the rest; then each runs, and one that is refused, or fails,
    is reported without stopping the others, and each that ran is reported as `done`. Exits 1 if any was refused.
    `actions` are (label, a factory for the action): a fresh one to plan and another to run, since a plan is checked
    again inside the lock."""

    def show(plan: list[str]) -> bool:
        for line in plan:
            out.print(outcome(line))
        return False

    def refused_(label: str, e: Refused) -> None:
        err.print(Text(f"refused   {label}: {e}", style="bold red"))

    failed, ready = False, []
    for label, make in actions:
        try:
            make().perform(show)
            ready.append((label, make))
        except Refused as e:
            refused_(label, e)
            failed = True
    if dry or not ready:
        if dry:
            out.print(Text("dry run; nothing changed", style="dim"))
        raise typer.Exit(1 if failed else 0)
    confirmed(yes, dry, prompt.format(", ".join(label for label, _ in ready)))
    for label, make in ready:
        try:
            make().perform()
            out.print(Text(f"{done:<9} {label}", style="green"))
        except Refused as e:
            refused_(label, e)
            failed = True
    raise typer.Exit(1 if failed else 0)


# --- options several commands take -----------------------------------------------------------------------


@dataclass
class Options:
    """The global options, as `claudestra` itself took them; a command may also take each after its name."""

    json: bool = False
    yes: bool = False
    dry: bool = False


OPTIONS = Options()


def _global(name: str):
    """A command's own copy of a global option: given after the command, or else as given before it."""
    return lambda value: value or getattr(OPTIONS, name)


# Each is hidden from a command's help, since `claudestra -h` lists them once.
Dry = Annotated[bool, typer.Option("--dry-run", "-n", hidden=True, callback=_global("dry"))]
Yes = Annotated[bool, typer.Option("--yes", "-y", hidden=True, callback=_global("yes"))]
AsJson = Annotated[bool, typer.Option("--json", hidden=True, callback=_global("json"))]
Socket = Annotated[str | None, typer.Option(hidden=True, help="A tmux socket other than the default (tests).")]
CopyMemory = Annotated[
    bool,
    typer.Option(
        "--copy-memory",
        help="Also copy the project's auto-memory, adding what the destination lacks, overwriting nothing.",
    ),
]
Force = Annotated[bool, typer.Option("--force", help="Stop a session even in the middle of a turn.")]


ClaudePath = Annotated[
    str | None,
    typer.Option(
        "--claude",
        help="The claude to run, by exact path (the login unit records it); the user's or the login unit's only.",
    ),
]


def claude_to_run(caller_kind: str, override: str | None, socket: str | None) -> str:
    """The claude to run: --claude from the user or the login unit, a test stand-in on a test socket, or PATH's."""
    if override:
        if caller_kind not in ("human", "login"):
            raise fail("refused: --claude is honoured for the user and the login unit only")
        return override
    if test := os.environ.get("CAM_CLAUDE"):
        if not socket:
            raise fail("refused: CAM_CLAUDE is honoured only with --socket (a test tmux server)")
        return test
    if exe := shutil.which("claude"):
        return exe
    raise fail("claude is not on PATH; give its path with --claude")
