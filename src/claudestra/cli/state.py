"""One run of the command line, as everything under cli/ sees it: the line as it was given, the global options,
who answers its questions, and the context it acts in. It is made where the run begins (`base.Group.main`) and is
the current one until the run ends, so no module keeps any of this for itself.

A caller in this process (the tests) hands the run what a shell cannot, as click's `obj`: a `Given`, the context to
act in and who answers. A command run from a shell has none, and gets this machine's context and the terminal.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from ..context import Context

if TYPE_CHECKING:
    from .prompt import Prompter


@dataclass
class Options:
    """The global options, as given before the command or after it."""

    json: bool = False
    yes: bool = False
    dry: bool = False


@dataclass(frozen=True)
class Given:
    """What a caller in this process hands the command line: the context it acts in, and who answers its
    questions."""

    context: Context
    prompter: Prompter


@dataclass
class Cli:
    line: list[str]  # the command line as given, without the program's name
    prompter: Prompter
    options: Options = field(default_factory=Options)
    context: Context | None = None  # the one this run acts in, once its options have said which

    _current: ClassVar[Cli | None] = None

    def __post_init__(self) -> None:
        # The one thing read from the line before it is parsed: a line that does not parse is refused as JSON
        # under --json, and that refusal comes before any option has a value.
        self.options.json = "--json" in self.words

    @property
    def words(self) -> list[str]:
        """The line up to a `--`, after which nothing is an option."""
        return self.line[: self.line.index("--")] if "--" in self.line else self.line

    @property
    def asks_for_help(self) -> bool:
        """Whether the line asks for help, which is the same for everyone and changes nothing."""
        return any(word in ("-h", "--help") for word in self.words) or self.words[:1] == ["help"]

    @classmethod
    def current(cls) -> Cli:
        if cls._current is None:
            raise RuntimeError("no command line is running; claudestra's app begins one")
        return cls._current

    @contextmanager
    def active(self) -> Iterator[Cli]:
        """This run as the current one for the duration, the one before it put back after."""
        previous, Cli._current = Cli._current, self
        try:
            yield self
        finally:
            Cli._current = previous
