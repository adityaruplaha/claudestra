"""Every question claudestra asks a person, and the one place that decides whether a person is there to ask.

A command asks through the functions here (`select`, `select_many`, `confirm`, `text`, `path`), and nothing else
under `claudestra` imports a prompt library: `rich.prompt` here, for a yes or no and for typed text, and Textual in
`pickers.py`, for the lists. Who answers is the run's `Prompter` (`state.Cli`): the `Terminal` here, or whatever a
caller in this process handed the command line.

The rules are the same for every question. Off a terminal, which is how a session runs claudestra, nothing is
asked: a question that stands for a value refuses, naming what to give in its place. A question left unanswered
(escape, ctrl-c) ends the command with status 130, having changed nothing (`Cancelled`); a yes or no left
unanswered is a no.

A question returns a value and does nothing else, so what follows it (an action, with its plan, its confirmation
and its lock) is the command's. Another full-screen or inline question, such as a table to edit, is a Textual app
in a module of its own beside `pickers.py`, a method on `Prompter` that returns what was chosen, and a function
here that applies these rules to it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from typing import Protocol

import typer
from rich.prompt import Confirm, Prompt
from rich.text import Text

from .. import ui
from ..state import Cli
from ..ui import Cell

Row = tuple[Cell, ...]  # a choice as a list shows it: its cells, in the columns the list names
Choice = tuple[str, Row]  # a value, and its row


class Cancelled(typer.Exit):
    """A question left unanswered: the command ends, with the status a shell gives an interrupted one."""

    def __init__(self) -> None:
        super().__init__(130)


class Prompter(Protocol):
    """Who answers. Each question gives its answer, or None where it was left unanswered."""

    def interactive(self) -> bool:
        """Whether a person is there to ask."""
        ...

    def select(self, message: str, choices: list[Choice], columns: tuple[str, ...], current: str | None) -> str | None:
        """The value of one choice, the pointer on `current` to begin with."""
        ...

    def select_many(
        self, message: str, choices: list[Choice], columns: tuple[str, ...], checked: frozenset[str]
    ) -> list[str] | None:
        """The values of the choices ticked, those in `checked` ticked to begin with."""
        ...

    def confirm(self, message: str, default: bool) -> bool | None: ...

    def text(self, message: str, default: str) -> str | None:
        """A line of text; Enter alone gives `default`."""
        ...

    def path(self, message: str, start: Path) -> str | None:
        """A path, as typed; Enter alone gives `start`."""
        ...


def _pickers() -> ModuleType:
    """The lists, loaded when the first is shown: Textual takes a third of a second to import, which only a
    command that shows a list should pay."""
    from . import pickers

    return pickers


class _Line(Prompt):
    prompt_suffix = " "  # the questions end in their own colon


class Terminal:
    """The person at this process's terminal."""

    def interactive(self) -> bool:
        """A Claude session's commands have no terminal, so a session is never asked."""
        return sys.stdin.isatty() and sys.stdout.isatty()

    def select(self, message: str, choices: list[Choice], columns: tuple[str, ...], current: str | None) -> str | None:
        return _pickers().one(message, choices, columns, current)

    def select_many(
        self, message: str, choices: list[Choice], columns: tuple[str, ...], checked: frozenset[str]
    ) -> list[str] | None:
        return _pickers().many(message, choices, columns, checked)

    def confirm(self, message: str, default: bool) -> bool | None:
        try:
            return Confirm.ask(Text(message), console=ui.out, default=default)
        except (KeyboardInterrupt, EOFError):
            ui.out.print()
            return None

    def text(self, message: str, default: str) -> str | None:
        try:
            return _Line.ask(Text(message), console=ui.out, default=default, show_default=bool(default))
        except (KeyboardInterrupt, EOFError):
            ui.out.print()
            return None

    def path(self, message: str, start: Path) -> str | None:
        return self.text(message, str(start))


def interactive() -> bool:
    """Whether this run has a person to ask."""
    return Cli.current().prompter.interactive()


def _need(what: str) -> None:
    if not interactive():
        raise ui.fail(f"give {what}; claudestra picks it from a list only at a terminal")


def _answered[T](answer: T | None) -> T:
    if answer is None:
        raise Cancelled
    return answer


def _offered(choices: list[Choice], what: str) -> None:
    _need(what)
    if not choices:
        raise ui.fail(f"there is no {what} to choose from")


def select(
    message: str, choices: list[Choice], what: str, columns: tuple[str, ...] = (), current: str | None = None
) -> str:
    """One value, picked from a table that filters as one types, the pointer on `current` to begin with. `what`
    is what to give in its place, as a refusal names it."""
    _offered(choices, what)
    return _answered(Cli.current().prompter.select(message, choices, columns, current))


def select_many(
    message: str,
    choices: list[Choice],
    what: str,
    columns: tuple[str, ...] = (),
    checked: frozenset[str] = frozenset(),
    none: bool = False,
) -> list[str]:
    """Any number of values, ticked in a table that filters as one types, those in `checked` ticked to begin
    with; at least one unless `none`, where ticking none is an answer."""
    _offered(choices, what)
    answer = _answered(Cli.current().prompter.select_many(message, choices, columns, checked))
    if not answer and not none:
        raise Cancelled
    return answer


def confirm(message: str, default: bool = False) -> bool:
    """A yes or a no. Whether to ask at all is the caller's: a change is not asked about off a terminal."""
    return bool(Cli.current().prompter.confirm(message, default))


def text(message: str, what: str, default: str = "") -> str:
    """A line of text, typed, with `default` for Enter alone."""
    _need(what)
    return _answered(Cli.current().prompter.text(message, default))


def path(message: str, what: str, start: Path) -> str:
    """A path, typed, with `start` for Enter alone."""
    _need(what)
    return _answered(Cli.current().prompter.path(message, start))
