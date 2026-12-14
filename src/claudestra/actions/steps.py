"""Steps: how an action made of several pieces of work runs them (docs/architecture.md §5).

A step is one piece: it says what it will do (`plan`) and does it (`apply`), and as it does, pushes onto the
action's undo stack whatever would put that back. It has no verb and no rule of its own, since it is taken as
part of its action, under that action's rule; a step that is another action (`Part`) is authorized by that
action's own rule, before any step runs.

`Steps` runs them in order, inside the lock its action holds. A step that waits on another process (`waits`) runs
with the lock let go, so that nothing else on the machine is held up by the wait, and the session waited on may
run claudestra itself; once the lock is taken again the disk is read again, and the step after it is checked
against what is found.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from ..context import Context
from ..errors import Refused
from ..ops.common import Undo
from ..plan import Item, Plan
from .base import Action

POLL = 0.5  # seconds between two looks at what a wait is for


def wait_for[T](what: str, condition: Callable[[], T | None], seconds: float) -> T:
    """Hold until `condition` is true, and give what it gave; refused once `seconds` have passed without it."""
    if not (found := Context.current().clock.wait_until(condition, seconds, POLL)):
        raise Refused(f"gave up waiting {seconds:g}s for {what}")
    return found


class Step:
    waits: ClassVar[bool] = False  # True: it waits on another process, and changes no file, so it runs unlocked

    def check(self) -> None:
        """Refuse a step that is not possible now, asked just before it runs; nothing by default."""

    def authorize(self) -> None:
        """Refuse a step the subject may not take, where it is an action with a rule of its own."""

    def plan(self) -> Plan:
        """What it will do: the lines a person is shown, and the facts `apply` runs on."""
        raise NotImplementedError

    def apply(self, plan: Plan, undo: Undo) -> Any:
        """Do what the plan says, pushing onto `undo` what puts it back; what was done, as data."""
        raise NotImplementedError


class Part(Step):
    """An action taken as a step of another: checked, authorized, planned and applied as itself, and undone
    as it says, where it can be."""

    def __init__(self, action: Action):
        self.action = action

    def check(self) -> None:
        self.action.check()

    def authorize(self) -> None:
        self.action.authorize()

    def plan(self) -> Plan:
        return self.action.plan()

    def apply(self, plan: Plan, undo: Undo) -> Any:
        result = self.action.apply(plan)
        if self.action.reversible:
            undo.push(self.action.verb, self.action.undo)
        return result


class Wait(Step):
    """Hold until a condition is true, and refuse once `seconds` have passed without it."""

    waits = True

    def __init__(self, what: str, condition: Callable[[], bool], seconds: float):
        self.what, self.condition, self.seconds = what, condition, seconds

    def plan(self) -> Plan:
        return Plan.of([f"wait up to {self.seconds:g}s for {self.what}"])

    def apply(self, plan: Plan, undo: Undo) -> None:
        wait_for(self.what, self.condition, self.seconds)


class Steps:
    """Steps in order. It stops at the first that fails, then takes its `always` parts (such as stopping what it
    started). Whether what was done is put back is its action's to say, through the undo stack it runs them on;
    one whose action leaves what was done in place (`partial`) says how far it got. Each step is checked and
    planned just before it runs, since an earlier step changes what a later one finds."""

    def __init__(self, steps: list[Step], always: list[Part] | None = None, partial: bool = False):
        self.steps, self.always, self.partial = steps, always or [], partial

    def authorize(self) -> None:
        """Every step's permission, before the first runs."""
        for step in self.steps + self.always:
            step.authorize()

    def plan(self) -> tuple[Item, ...]:
        return tuple(item for step in self.steps for item in step.plan().items)

    def run(self, undo: Undo) -> list[Any]:
        """What each step did, in order."""
        results: list[Any] = []
        done = 0
        failure: BaseException | None = None
        try:
            for step in self.steps:
                results.append(self._take(step, undo))
                done += 1
        except BaseException as e:  # noqa: BLE001 - re-raised below, after the closing steps
            failure = e
        closing: list[str] = []
        for step in self.always:  # every closing step is tried, and none hides the failure that came first
            try:
                results.append(self._take(step, undo))
            except Exception as e:  # noqa: BLE001
                closing.append(f"{step.action.verb}: {e}")
        if failure is not None:
            if isinstance(failure, Refused) and self.partial:
                note = f"; then {'; '.join(closing)}" if closing else ""
                raise Refused(f"{failure} (after {done} of {len(self.steps)} steps{note})") from failure
            raise failure
        if closing:
            raise Refused(f"the work was done, but closing it failed: {'; '.join(closing)}")
        return results

    @staticmethod
    def _take(step: Step, undo: Undo) -> Any:
        c = Context.current()
        step.check()
        plan = step.plan()
        if not step.waits:
            return step.apply(plan, undo)
        try:
            with c.lock.released():
                return step.apply(plan, undo)
        finally:
            c.refresh()  # what the wait was for has happened, or has not: the next step reads it fresh
