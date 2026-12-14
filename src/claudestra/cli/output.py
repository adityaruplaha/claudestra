"""The one output layer: every command returns its result, and the app prints it here (base.py's `result_callback`),
as text at a terminal or as JSON with --json, the same from every command.

A reading command returns a `Shown`: its record and how it reads at a terminal. A changing command returns its
`Changes`, one `Change` for each thing it acts on: its plan, whether it ran, what it reported, or why it was
refused. An action gives its plan and what it did as data (plan.py, and the result types of runners/ and
actions/); `told` is the one place either becomes lines for a terminal and a record for --json. At a terminal a change is printed as it happens, since it may take a while and asks before it runs; with
--json nothing is printed until the end, when the record is. Errors that end a command before it has a result go
through `ui.fail`, on standard error, as JSON with --json."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field, is_dataclass
from pathlib import Path
from typing import Any

import typer
from rich.console import Console, RenderableType
from rich.text import Text

from ..actions.base import PLAN_CHANGED, Action
from ..actions.session_compact import Compacted
from ..actions.session_spawn import Spawned, spawned_line
from ..actions.session_stop import Ended
from ..actions.staff_rotate import Pending, Rotated
from ..errors import Refused, Unchanged
from ..plan import Did, Plan
from ..runners import Cleared, Exited, NotHere, Running, Started, Stopped, Unconfirmed, sentence
from ..vocabulary import Outcome
from . import prompt
from .state import Cli
from .ui import err, fail, out, plan_line


class Result(ABC):
    """What a command returns: a record for --json, and what it shows at a terminal."""

    verbatim = False  # True: printed as it is, unwrapped, to be pasted or sourced (`Verbatim`)

    @property
    def code(self) -> int:
        """The exit status the command ends with."""
        return 0

    @abstractmethod
    def record(self) -> Any: ...

    @abstractmethod
    def render(self) -> Iterable[RenderableType]: ...


def show(result: Result | None) -> None:
    """Print a command's result, and end with its exit status. A command with nothing to show returns None."""
    if result is None:
        return
    if Cli.current().options.json:
        print(json.dumps(result.record(), indent=2, default=str))
    else:
        for r in result.render():
            out.print(r, soft_wrap=result.verbatim)
    if result.code:
        raise typer.Exit(result.code)


@dataclass
class Shown(Result):
    """What a reading command read: its record, and how it reads at a terminal."""

    data: Any
    text: Sequence[RenderableType] = ()
    status: int = 0

    @property
    def code(self) -> int:
        return self.status

    def record(self) -> Any:
        return self.data

    def render(self) -> Iterable[RenderableType]:
        return self.text


@dataclass
class Verbatim(Result):
    """Text a command gives to be pasted or sourced as it is (a drop-in, a completion script): printed unwrapped
    and unstyled, and under --json, the text under its `key`."""

    key: str
    text: str
    verbatim = True

    def record(self) -> dict:
        return {self.key: self.text}

    def render(self) -> Iterable[RenderableType]:
        return [Text(self.text.removesuffix("\n"))]


# How a start or a stop reads at a terminal, by how it ended.
OUTCOMES = {
    Outcome.STARTED: "green",
    Outcome.STOPPED: "green",
    Outcome.RUNNING: "cyan",
    Outcome.CLEARED: "yellow",
    Outcome.EXITED: "yellow",
    Outcome.UNCONFIRMED: "",
    Outcome.NOT_HERE: "dim",
}


@dataclass
class Told:
    """What an action did, as it is told: the lines a terminal shows, each with its style, and the record --json
    gives as the change's `result`."""

    lines: list[Text]
    record: Any

    @classmethod
    def plainly(cls, lines: Iterable[str], record: Any) -> Told:
        return cls([Text(line) for line in lines], record)


def told(result: Any) -> Told:
    """What an action's `apply` returned, as it is told. The one place a result becomes text or JSON."""
    match result:
        case None:
            return Told([], None)
        case Running() | Started() | Exited() | Unconfirmed() | NotHere() | Cleared() | Stopped():
            line = sentence(result)
            return Told([Text(line, style=OUTCOMES[result.kind])], line)
        case Ended():
            stop = told(result.stop)
            return Told([*(Text(line) for line in result.before), *stop.lines], "\n".join(result.lines))
        case Spawned():
            lines = [spawned_line(result), f"session {result.session}"]
            return Told(
                [Text(lines[0], style=OUTCOMES[result.start.kind]), Text(lines[1], style="bold")], "\n".join(lines)
            )
        case Rotated(undone=True):
            line = f"{sentence(result.start)}; the rotation is undone and still pending"
            return Told([Text(line, style=OUTCOMES[result.start.kind])], line)
        case Rotated():
            lines = [sentence(result.start), f"session {result.session}"]
            return Told(
                [Text(lines[0], style=OUTCOMES[result.start.kind]), Text(lines[1], style="bold")], "\n".join(lines)
            )
        case Pending(pending=True):
            return Told.plainly(
                line := [f"a rotation is pending for {result.name!r}; its next start carries it out"], line[0]
            )
        case Pending():
            return Told.plainly(line := [f"no rotation is pending for {result.name!r} now"], line[0])
        case Compacted() | Did():
            return Told.plainly(result.lines, list(result.lines))
        case str():
            return Told.plainly(result.splitlines(), result)
        case Path():
            return Told([], str(result))
        case _ if is_dataclass(result) and not isinstance(result, type):
            return Told([], asdict(result))
    raise TypeError(f"no way to tell a {type(result).__name__}")


@dataclass
class Change:
    """One action on one thing: its plan, whether it ran, what it reported, or why it was refused."""

    target: str
    plan: list[str] = field(default_factory=list)
    done: bool = False
    report: list[str] = field(default_factory=list)
    result: Any = None  # what it did, as `told` records it
    refused: str | None = None
    unchanged: str | None = None  # what was asked for holds already, so nothing was done


Said = str | Callable[[Any], str] | None


def _agreed(question: str) -> bool:
    """The user's yes to a question at a terminal; anything else ends the command, saying nothing changed."""
    if not prompt.confirm(question):
        raise fail("nothing changed")
    return True


def asking() -> bool:
    """Whether the user is there to be asked and shown what a change would do: at a terminal, outside --json, which
    shows nothing until the end."""
    return prompt.interactive() and not Cli.current().options.json


def offering() -> bool:
    """Whether an offer (`Changes.offer`) is put to anyone: where the user is asked (`asking`), or with --yes,
    which takes it."""
    return Cli.current().options.yes or asking()


class Changes(Result):
    """What a changing command did, thing by thing (docs/design.md §2): one action on one thing is all or nothing
    (`one`); the same action on several things is a loop (`each`), every plan shown first, one question for the
    rest, and each refusal reported without stopping the others; an action the command offers, rather than one
    asked for, is taken only on a yes (`offer`).

    A command that reads something before it changes anything (`audit --fix`'s findings) gives what it read as
    `read`, shown at once and kept in the record under `key`; its status is the command's where nothing was
    refused. A change is told on `console`: standard output, or standard error for the offer made before a command
    runs."""

    def __init__(self, read: Shown | None = None, key: str = "", console: Console = out) -> None:
        self.changes: list[Change] = []
        self.read, self.key, self.console = read, key, console
        for part in read.render() if read else ():
            self.say(part)

    @property
    def code(self) -> int:
        return 1 if any(ch.refused for ch in self.changes) else self.read.code if self.read else 0

    def record(self) -> dict:
        read = {self.key: self.read.record()} if self.read else {}
        return {**read, "dry_run": Cli.current().options.dry, "changes": [asdict(ch) for ch in self.changes]}

    def render(self) -> Iterable[RenderableType]:
        return ()  # printed as it happened

    def entry(self, target: str) -> Change:
        for ch in self.changes:
            if ch.target == target:
                return ch
        self.changes.append(ch := Change(target))
        return ch

    def say(self, line: RenderableType, error: bool = False) -> None:
        if not Cli.current().options.json:
            (err if error else self.console).print(line)

    def confirm(self, question: str = "Go ahead?") -> bool:
        """Whether to go on once the plans are shown: not for a dry run; without asking for --yes or off a terminal
        (a Claude session's commands have none); otherwise the user says. It is asked before claudestra takes its
        lock, so a question left open never holds up another claudestra."""
        options = Cli.current().options
        if options.dry:
            self.say(Text("dry run; nothing changed", style="dim"))
            return False
        if options.yes or not prompt.interactive():
            return True
        if options.json:
            raise fail("with --json the plan is not shown, so at a terminal a change needs --yes; --dry-run shows it")
        return _agreed(question)

    def _shown(self, ch: Change, plan: Plan, style: str | None) -> None:
        ch.plan += plan.lines
        for item in plan.items:
            self.say(plan_line(item, style))

    def _done(self, ch: Change, result: Any, said: Said, style: str | None) -> None:
        tell = told(result)
        ch.done, ch.result = True, tell.record
        ch.report += [line.plain for line in tell.lines]
        if said is not None:
            self.say(Text(said(result) if callable(said) else said, style="green"))
        else:
            for line in tell.lines:
                self.say(line if style is None else Text(line.plain, style=style))

    def one(
        self,
        target: str,
        action: Action,
        question: str = "Go ahead?",
        said: Said = None,
        style: str | None = None,
        confirm: Callable[[], bool] | None = None,
    ) -> Any:
        """One action on one thing: its plan shown, confirmed, and run, checked again inside the lock against the
        plan shown; what it did, or None. `said` is what a terminal is told once it has run, in place of the
        lines it reported; `style` is how every line of it is printed, in place of each line's own; `confirm`
        asks in place of the usual question."""
        ch = self.entry(target)
        going = False

        def decide(plan: Plan) -> bool:
            nonlocal going
            ch.plan = []
            self._shown(ch, plan, style)
            going = confirm() if confirm else self.confirm(question)
            return going

        try:
            result = action.perform(decide)
        except Unchanged as e:
            self.unchanged(ch, e)
            return None
        except Refused as e:
            ch.refused = str(e)
            self.say(Text(f"refused: {e}", style="bold red"), error=True)
            return None
        if going:
            self._done(ch, result, said, style)
        return result

    def offer(self, target: str, action: Action, question: str, *, yes_takes: bool = True) -> Any:
        """An action the command offers rather than one it was asked for (setup's steps, doctor's Remote Control):
        as `one`, but where the user says no at the terminal it is passed over, rather than ending the command,
        and where no one can be asked (`offering`) it is not taken. --yes takes it, unless `yes_takes` is off,
        for an offer that stands beside a command about something else; a dry run stops at its plan."""

        def taken() -> bool:
            options = Cli.current().options
            if options.yes and not options.dry and not yes_takes:
                return False
            if options.dry or options.yes:
                return self.confirm()
            return asking() and prompt.confirm(question)

        return self.one(target, action, confirm=taken)

    def plan(self, target: str, action: Action, style: str | None = None) -> Plan | None:
        """Show what an action would do, and do nothing: the plan shown, or None where it may not go ahead."""
        ch = self.entry(target)
        plans: list[Plan] = []

        def shown(plan: Plan) -> bool:
            plans.append(plan)
            self._shown(ch, plan, style)
            return False

        try:
            action.perform(shown)
            return plans[0]
        except Unchanged as e:
            self.unchanged(ch, e)
            return None
        except Refused as e:
            self.refuse(ch, e)
            return None

    def run(self, target: str, action: Action, shown: Plan, said: Said = None, style: str | None = None) -> bool:
        """Run an action whose plan was shown and confirmed; whether it ran. `shown` is the plan `plan` gave for
        the same thing: the action is a fresh one, so it is refused where what it would do is no longer that, and
        checked against it again inside the lock. A refusal is reported, and the command goes on to the next
        thing."""

        def as_shown(plan: Plan) -> bool:
            if plan != shown:
                raise Refused(PLAN_CHANGED)
            return True

        return self._run(target, action, as_shown, said, style)

    def then(self, target: str, action: Action, said: Said = None, style: str | None = None) -> bool:
        """Run an action that follows one that has just run on the same thing, on its own plan, which could not be
        shown before the first had run (a restart's start); whether it ran."""
        return self._run(target, action, lambda plan: True, said, style)

    def _run(
        self, target: str, action: Action, go_ahead: Callable[[Plan], bool], said: Said, style: str | None
    ) -> bool:
        ch = self.entry(target)
        try:
            result = action.perform(go_ahead)
        except Unchanged as e:
            self.unchanged(ch, e)
            return False
        except Refused as e:
            self.refuse(ch, e)
            return False
        self._done(ch, result, said, style)
        return True

    def unchanged(self, ch: Change, e: Unchanged) -> None:
        ch.unchanged = str(e)
        self.say(Text(f"nothing to change: {e}", style="yellow"))

    def refuse(self, ch: Change, e: Refused) -> None:
        ch.refused = str(e)
        self.say(Text(f"refused   {ch.target}: {e}", style="bold red"), error=True)

    def note(self, target: str, line: RenderableType) -> None:
        """A line about a thing that is neither its plan nor a refusal, such as a step skipped on the way."""
        self.entry(target).report.append(str(line))
        self.say(line)

    def each(self, actions: list[tuple[str, Callable[[], Action]]], question: str, done: str) -> Changes:
        """The same action on several things, each an action of its own: every plan first, with the refusals; one
        question for the rest; then each runs, and each that ran is reported as `done`. `actions` are (what it
        acts on, a factory for its action): a fresh one to plan and another to run, which is refused where its
        plan is no longer the one shown."""
        ready = [(target, make, plan) for target, make in actions if (plan := self.plan(target, make())) is not None]
        if ready and self.confirm(question.format(", ".join(target for target, _, _ in ready))):
            for target, make, plan in ready:
                self.run(target, make(), plan, said=f"{done:<9} {target}")
        return self
