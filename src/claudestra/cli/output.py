"""The one output layer: every command returns its result, and the app prints it here (base.py's `result_callback`),
as text at a terminal or as JSON with --json, the same from every command.

A reading command returns a `Shown`: its record and how it reads at a terminal. A changing command returns its
`Changes`, one `Change` for each thing it acts on: its plan, whether it ran, what it reported, or why it was
refused. At a terminal a change is printed as it happens, since it may take a while and asks before it runs; with
--json nothing is printed until the end, when the record is. Errors that end a command before it has a result go
through `ui.fail`, on standard error, as JSON with --json."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

import questionary
import typer
from rich.console import RenderableType
from rich.text import Text

from ..actions.base import PLAN_CHANGED
from ..errors import Refused, Unchanged
from . import ui
from .ui import OPTIONS, err, fail, out, outcome


class Result(ABC):
    """What a command returns: a record for --json, and what it shows at a terminal."""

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
    if OPTIONS.json:
        print(json.dumps(result.record(), indent=2, default=str))
    else:
        for r in result.render():
            out.print(r)
    if result.code:
        raise typer.Exit(result.code)


@dataclass
class Shown(Result):
    """What a reading command read: its record, and how it reads at a terminal."""

    data: Any
    text: list[RenderableType] = field(default_factory=list)
    status: int = 0

    @property
    def code(self) -> int:
        return self.status

    def record(self) -> Any:
        return self.data

    def render(self) -> Iterable[RenderableType]:
        return self.text


def lines_of(result: Any) -> list[str]:
    """The lines an action's run reported: a line, several, a list of them, or none."""
    if result is None:
        return []
    if isinstance(result, str):
        return result.splitlines()
    if isinstance(result, list | tuple):
        return [str(x) for x in result]
    return []


@dataclass
class Change:
    """One action on one thing: its plan, whether it ran, what it reported, or why it was refused."""

    target: str
    plan: list[str] = field(default_factory=list)
    done: bool = False
    report: list[str] = field(default_factory=list)
    result: Any = None
    refused: str | None = None
    unchanged: str | None = None  # what was asked for holds already, so nothing was done


Said = str | Callable[[Any], str] | None


class Changes(Result):
    """What a changing command did, thing by thing (docs/design.md §2): one action on one thing is all or nothing
    (`one`); the same action on several things is a loop (`each`), every plan shown first, one question for the
    rest, and each refusal reported without stopping the others."""

    def __init__(self) -> None:
        self.changes: list[Change] = []

    @property
    def code(self) -> int:
        return 1 if any(ch.refused for ch in self.changes) else 0

    def record(self) -> dict:
        return {"dry_run": OPTIONS.dry, "changes": [asdict(ch) for ch in self.changes]}

    def render(self) -> Iterable[RenderableType]:
        return ()  # printed as it happened

    def entry(self, target: str) -> Change:
        for ch in self.changes:
            if ch.target == target:
                return ch
        self.changes.append(ch := Change(target))
        return ch

    def say(self, line: RenderableType, error: bool = False) -> None:
        if not OPTIONS.json:
            (err if error else out).print(line)

    def confirm(self, prompt: str = "Go ahead?") -> bool:
        """Whether to go on once the plans are shown: not for a dry run; without asking for --yes or off a terminal
        (a Claude session's commands have none); otherwise the user says. It is asked before claudestra takes its
        lock, so a question left open never holds up another claudestra."""
        if OPTIONS.dry:
            self.say(Text("dry run; nothing changed", style="dim"))
            return False
        if OPTIONS.yes or not ui.interactive():  # tests stand in for ui.interactive
            return True
        if OPTIONS.json:
            raise fail("with --json the plan is not shown, so at a terminal a change needs --yes; --dry-run shows it")
        if not questionary.confirm(prompt, default=False).ask():
            raise fail("nothing changed")
        return True

    def _done(self, ch: Change, result: Any, said: Said, show: Callable[[str], RenderableType]) -> None:
        ch.done, ch.result = True, result
        reported = lines_of(result)
        ch.report += reported
        if said is not None:
            self.say(Text(said(result) if callable(said) else said, style="green"))
        else:
            for line in reported:
                self.say(show(line))

    def one(
        self,
        target: str,
        action,
        prompt: str = "Go ahead?",
        said: Said = None,
        show: Callable[[str], RenderableType] = outcome,
        confirm: Callable[[], bool] | None = None,
    ) -> Any:
        """One action on one thing: its plan shown, confirmed, and run, checked again inside the lock against the
        plan shown; what its run returned, or None. `said` is what a terminal is told once it has run, in place
        of the lines it reported; `confirm` asks in place of the usual question."""
        ch = self.entry(target)
        going = False

        def decide(plan: list[str]) -> bool:
            nonlocal going
            ch.plan = list(plan)
            for line in plan:
                self.say(show(line))
            going = confirm() if confirm else self.confirm(prompt)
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
            self._done(ch, result, said, show)
        return result

    def plan(self, target: str, action, show: Callable[[str], RenderableType] = outcome) -> list[str] | None:
        """Show what an action would do, and do nothing: the plan shown, or None where it may not go ahead."""
        ch = self.entry(target)
        plan: list[str] = []

        def shown(lines: list[str]) -> bool:
            plan.extend(lines)
            ch.plan += lines
            for line in lines:
                self.say(show(line))
            return False

        try:
            action.perform(shown)
            return plan
        except Unchanged as e:
            self.unchanged(ch, e)
            return None
        except Refused as e:
            self.refuse(ch, e)
            return None

    def run(
        self,
        target: str,
        action,
        shown: list[str],
        said: Said = None,
        show: Callable[[str], RenderableType] = outcome,
    ) -> bool:
        """Run an action whose plan was shown and confirmed; whether it ran. `shown` is the plan `plan` gave for
        the same thing: the action is a fresh one, so it is refused where what it would do is no longer that, and
        checked against it again inside the lock. A refusal is reported, and the command goes on to the next
        thing."""

        def as_shown(plan: list[str]) -> bool:
            if plan != shown:
                raise Refused(PLAN_CHANGED)
            return True

        return self._run(target, action, as_shown, said, show)

    def then(self, target: str, action, said: Said = None, show: Callable[[str], RenderableType] = outcome) -> bool:
        """Run an action that follows one that has just run on the same thing, on its own plan, which could not be
        shown before the first had run (a restart's start); whether it ran."""
        return self._run(target, action, lambda plan: True, said, show)

    def _run(
        self,
        target: str,
        action,
        go_ahead: Callable[[list[str]], bool],
        said: Said,
        show: Callable[[str], RenderableType],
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
        self._done(ch, result, said, show)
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

    def each(self, actions: list[tuple[str, Callable[[], Any]]], prompt: str, done: str) -> Changes:
        """The same action on several things, each an action of its own: every plan first, with the refusals; one
        question for the rest; then each runs, and each that ran is reported as `done`. `actions` are (what it
        acts on, a factory for its action): a fresh one to plan and another to run, which is refused where its
        plan is no longer the one shown."""
        ready = [(target, make, plan) for target, make in actions if (plan := self.plan(target, make())) is not None]
        if ready and self.confirm(prompt.format(", ".join(target for target, _, _ in ready))):
            for target, make, plan in ready:
                self.run(target, make(), plan, said=f"{done:<9} {target}")
        return self
