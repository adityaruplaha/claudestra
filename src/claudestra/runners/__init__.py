"""Runners start and stop sessions (docs/architecture.md §7). The names here are the ones other modules need
without importing a runner and its dependencies: what a runner is told to run, and what it reports back.

A runner plans a start or a stop, and reports one, as data: one class for each thing it would do and each way
it can end, holding the facts of that, with the `Outcome` that names it as its `kind`. Code that acts on one
reads its kind; `sentence` is the one place it becomes the line a person reads, and `planned` the line of a plan.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, assert_never

from ..plan import Item
from ..schema import CLAUDE_DEFAULTS, LaunchSettings
from ..vocabulary import Mark, Outcome

TMUX_SESSION = "claudestra"  # the tmux session claudestra keeps its sessions in, one window each


@dataclass(frozen=True)
class Launch:
    """What a runner needs to run a session, and nothing about who it is: its ID, the name it is shown
    and reached by, and the folder it resumes in without forking. A new session (`spawn`) is begun under
    that ID instead of resumed, with its first prompt if it has one and its launch settings; a resumed session
    keeps the settings it has."""

    session: str
    name: str
    folder: Path
    new: bool = False
    prompt: str | None = None
    settings: LaunchSettings = CLAUDE_DEFAULTS


# --- what a start would do, and what it reports ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Running:
    """It runs in its window already, so nothing was started."""

    kind: ClassVar[Outcome] = Outcome.RUNNING
    name: str


@dataclass(frozen=True)
class WouldStart:
    """What a start would run."""

    kind: ClassVar[Outcome] = Outcome.WOULD_START
    name: str
    folder: Path
    argv: tuple[str, ...]


@dataclass(frozen=True)
class Started:
    """It runs: Claude Code wrote the new run's session file."""

    kind: ClassVar[Outcome] = Outcome.STARTED
    name: str
    pid: int


@dataclass(frozen=True)
class Exited:
    """It exited at once; its window is kept, with its exit status."""

    kind: ClassVar[Outcome] = Outcome.EXITED
    name: str
    status: str


@dataclass(frozen=True)
class Unconfirmed:
    """Its window runs, but no session file appeared in the `waited` seconds a start allows."""

    kind: ClassVar[Outcome] = Outcome.UNCONFIRMED
    name: str
    waited: float


StartPlan = Running | WouldStart
StartResult = Running | Started | Exited | Unconfirmed


# --- what a stop would do, and what it reports ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class NotHere:
    """It has no window in claudestra's tmux; `pid` is its process where it runs elsewhere."""

    kind: ClassVar[Outcome] = Outcome.NOT_HERE
    name: str
    pid: int | None


@dataclass(frozen=True)
class WouldClear:
    """Its window holds a session that had exited, which a stop would clear away."""

    kind: ClassVar[Outcome] = Outcome.WOULD_CLEAR
    name: str
    status: str


@dataclass(frozen=True)
class Cleared:
    """The window of a session that had exited was cleared away."""

    kind: ClassVar[Outcome] = Outcome.CLEARED
    name: str
    status: str


@dataclass(frozen=True)
class WouldStop:
    """It runs in its window, which a stop would end."""

    kind: ClassVar[Outcome] = Outcome.WOULD_STOP
    name: str
    pid: int | None


@dataclass(frozen=True)
class Stopped:
    """It was stopped, and its window closed."""

    kind: ClassVar[Outcome] = Outcome.STOPPED
    name: str


StopPlan = NotHere | WouldClear | WouldStop
StopResult = NotHere | Cleared | Stopped


def planned(would: StartPlan | StopPlan) -> Item:
    """What a start or a stop would do, as a line of a plan: a change, or what is so already and is left."""
    return Item(sentence(would), Mark.SAME if isinstance(would, Running | NotHere) else Mark.CHANGE)


def sentence(result: StartPlan | StartResult | StopPlan | StopResult) -> str:
    """What a start or a stop would do, or did, as the line a person reads."""
    match result:
        case Running(name):
            return f"running   {name}"
        case WouldStart(name, folder, argv):
            return f"would start  {name}  in {folder}:  {shlex.join(argv)}"
        case Started(name, pid):
            return f"started   {name} (pid {pid})"
        case Exited(name, status):
            return f"exited    {name} at once (status {status}); its window is kept for `claudestra session attach`"
        case Unconfirmed(name, waited):
            return (
                f"started   {name}; no session file after {waited:g}s, so `claudestra session list` may show it "
                "stopped for a moment"
            )
        case NotHere(name, None):
            return f"not here  {name}"
        case NotHere(name, pid):
            return f"not here  {name} (it runs outside claudestra's tmux, pid {pid}; stop it there)"
        case WouldClear(name, status):
            return f"would clear  {name} (it had exited, status {status})"
        case Cleared(name, status):
            return f"cleared   {name} (it had exited, status {status})"
        case WouldStop(name, pid):
            return f"would stop  {name} (pid {pid})"
        case Stopped(name):
            return f"stopped   {name}"
        case _:
            assert_never(result)
