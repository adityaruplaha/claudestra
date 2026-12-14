"""Actions: a subject, a verb and an object (docs/architecture.md §5).

The subject is who is calling, as the context identifies it from the process chain; an action never
takes one as an argument. The verb is the action's class. The object is what it acts on: a session,
a trash entry, a machine, or nothing.

An action that changes something answers four questions, in order: `check()` (is it well formed and possible
now?), `authorize()` (may this subject do it?), `plan()` (what will happen?) and `apply(plan)` (do exactly that).
One that only reads answers the first two and `run()`.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import replace
from typing import Any, ClassVar

from .. import checks
from ..caller import Caller
from ..context import Context
from ..errors import Refused
from ..ops.common import Logged, locked, write_log
from ..paths import CONFIG_ENV
from ..plan import Did, Plan
from ..trust import machine_problem
from ..vocabulary import Kind, Outcome
from .permissions import Anyone, Rule

# What a run is refused with when its plan is not the one that was shown.
PLAN_CHANGED = "something changed while you were deciding; run it again to see the new plan"
# The doctor checks an action that changes session files depends on.
FS_CHECKS = ["pid-files", "proc-start", "slug-rule", "transcript-ids"]


def preamble(c: Context, needs: list[str], machine_known: bool = True) -> None:
    """What comes before every action that changes something: refuses a machine trust.yaml does not describe, a
    config with errors, another home or config given by anyone but the user, and a failing doctor check among
    those the action `needs`. An action that describes this machine in trust.yaml does not need it described
    already (`machine_known`)."""
    if machine_known and (why := machine_problem(c.machine.hostname, c.machine.machine_id, c.trust.machines)):
        raise Refused(f"this machine does not match trust.yaml: {why}")
    if c.trust.errors:
        raise Refused("the config has errors; see `claudestra config check`")
    if c.overridden and c.subject.kind != Kind.HUMAN:
        raise Refused(f"--home, --config and ${CONFIG_ENV} are honoured for the user only")
    on = checks.CheckInput(c.fs, c.trust, c.machine, c.chain, c.paths.unit)
    if failed := checks.require(on, needs):
        raise Refused("claudestra doctor fails " + "; ".join(f"{r.name} ({r.detail})" for r in failed))


class Action:
    verb: ClassVar[str]
    who: ClassVar[Rule]  # who may take it (permissions.py), declared by every action
    needs: ClassVar[list[str]]  # the doctor checks it depends on, declared by every action that changes something
    reversible: ClassVar[bool] = False  # if so, it overrides undo()
    changes: ClassVar[bool] = True  # False: no preamble, no confirmation, no lock, no log (ReadOnlyAction)
    locks: ClassVar[bool] = True  # False: all of perform but the lock (Attach, whose process becomes tmux)
    machine_known: ClassVar[bool] = (
        True  # False: the preamble does not require this machine in trust.yaml (ChangeMachine)
    )
    # False: taken whoever calls and whatever state the config is in, so with no preamble and no authorization,
    # and logged without naming the caller, who is never identified (InstallGuard)
    asks_who: ClassVar[bool] = True

    def __init_subclass__(cls, **kwargs):
        """An action that forgets who may take it, or which doctor checks it depends on where it changes
        something, or says it can be undone without saying how, fails when its module is imported rather than at
        the first refusal. So does one that takes `perform` for its own: the order is every action's."""
        super().__init_subclass__(**kwargs)
        if "perform" in cls.__dict__:
            raise TypeError(f"{cls.__name__} overrides perform; an action varies it through its flags")
        if "verb" in cls.__dict__ and not hasattr(cls, "who"):
            raise TypeError(f"{cls.__name__} does not declare who may take it")
        if "verb" in cls.__dict__ and cls.changes and not hasattr(cls, "needs"):
            raise TypeError(f"{cls.__name__} does not declare the doctor checks it needs")
        if cls.reversible and cls.undo is Action.undo:
            raise TypeError(f"{cls.__name__} is reversible but has no undo()")

    def __init__(self, obj: Any = None):
        self.object = obj

    @property
    def context(self) -> Context:
        return Context.current()

    @property
    def subject(self) -> Caller:
        return self.context.subject

    def check(self) -> None:
        """Refuse an action that is malformed or not possible now; nothing by default."""

    def authorize(self) -> None:
        """Refuse, saying why, unless its rule lets the subject take it."""
        self.who.require(self)

    def plan(self) -> Plan:
        """What it will do: the lines a person is shown, and the facts `apply` runs on."""
        return Plan.of([f"{self.verb} {getattr(self.object, 'id', self.object) or ''}".rstrip()])

    def apply(self, plan: Plan) -> Any:
        """Do what the plan says, and nothing it does not; what was done, as data."""
        raise NotImplementedError

    @property
    def about(self) -> str:
        """The session its log entry is about: its object's ID, where its object is a session."""
        return getattr(self.object, "id", "")

    def logged(self, plan: Plan, result: Any) -> Logged | list[Logged]:
        """What its log entry says once it has run: which session or trash entry it was done to, a sentence of
        detail, and how it ended. Where the action says nothing else, the detail is what it reported doing, step
        by step, or else its plan. An action made of other actions gives an entry for each."""
        lines = result.lines if isinstance(result, Did) else plan.lines
        return Logged(self.about, "; ".join(line.strip() for line in lines))

    def undo(self) -> None:
        raise NotImplementedError(f"{self.verb} cannot be undone")

    # --- performing it: what every action shares --------------------------------------------

    def perform(self, go_ahead: Callable[[Plan], bool] = lambda plan: True) -> Any:
        """Check, authorize and plan it; ask `go_ahead` with the plan (False for a dry run or a no); then, inside
        the lock, check, authorize and plan again from a fresh read of the disk, refuse if the plan is not the
        one that was shown, apply it, and log it, unless its plan held no change. Returns what `apply` returns, or
        None if it did not run. An action that changes nothing is only checked, authorized and run, and returns
        what it read."""
        c = self.context
        if self.changes and self.asks_who:
            preamble(c, self.needs, self.machine_known)
        self.check()
        if self.asks_who:
            self.authorize()
        if not self.changes:
            return self.run()
        shown = self.plan()
        if not go_ahead(shown):
            return None
        with locked() if self.locks else contextlib.nullcontext():
            c.refresh()
            self.check()
            if self.asks_who:
                self.authorize()
            plan = self.plan()
            if plan != shown:
                raise Refused(PLAN_CHANGED)
            by = self.subject.describe() if self.asks_who else ""  # as it stands before the action changes anything
            try:
                result = self.apply(plan)
            except Exception as e:
                write_log(by, self.verb, Logged(self.about, str(e), Outcome.FAILED))
                raise
            finally:
                c.refresh()  # what it changed is what the next reader sees
            if plan.changes:
                entries = self.logged(plan, result)
                for entry in entries if isinstance(entries, list) else [entries]:
                    write_log(by, self.verb, entry)
            return result

    def run(self) -> Any:
        """What an action that changes nothing read."""
        raise NotImplementedError


class SessionAction(Action):
    """An action on one session, which its rule usually allows by the subject's relation to it."""

    @property
    def session(self):
        return self.object

    @property
    def label(self) -> str:
        return self.context.name_of(self.object.id) or self.object.id


class Transaction(Action):
    """Actions done all or nothing: each is checked and authorized before any runs; they run in order
    under one lock; if one fails, those already run are undone, newest first. Every action but the last
    must be reversible, so nothing after an irreversible one can fail."""

    verb = "transaction"
    who = Anyone("each step is authorized as its own verb")
    needs = []  # those of its steps, once it has them

    def __init__(self, actions: list[Action]):
        super().__init__(actions)
        if bad := [a.verb for a in actions[:-1] if not a.reversible]:
            raise Refused(f"{', '.join(bad)} cannot be undone, so it may only be a transaction's last step")
        self.actions = actions
        self.needs = sorted({n for a in actions for n in a.needs})

    def check(self) -> None:
        for a in self.actions:
            a.check()

    def authorize(self) -> None:
        for a in self.actions:
            a.authorize()

    def plan(self) -> Plan:
        """Its steps' plans, one after another; the facts are those plans, each for its own step."""
        plans = tuple(a.plan() for a in self.actions)
        return Plan(tuple(item for p in plans for item in p.items), plans)

    def apply(self, plan: Plan) -> list[Any]:
        done, results = [], []
        try:
            for a, its in zip(self.actions, plan.facts, strict=True):
                results.append(a.apply(its))
                done.append(a)
        except Exception as failure:
            # Every undo is tried, newest first, even if one fails; the original failure is what is
            # raised, with what could not be put back said alongside it.
            stuck = []
            for a in reversed(done):
                try:
                    a.undo()
                except Exception as e:
                    stuck.append(f"{a.verb}: {e}")
            if stuck:
                raise Refused(f"{failure}; and these could not be undone: {'; '.join(stuck)}") from failure
            raise
        return results

    def logged(self, plan: Plan, result: list[Any]) -> list[Logged]:
        """Each step's own entry, under its own verb, in order."""
        entries = []
        for a, its, got in zip(self.actions, plan.facts, result, strict=True):
            said = a.logged(its, got)
            entries += [replace(e, verb=e.verb or a.verb) for e in (said if isinstance(said, list) else [said])]
        return entries


class Workflow:
    """Steps in order, with waits between them; not all or nothing: it stops at the first failure,
    then runs its `always` steps (such as stopping what it started), and says how far it got. Every
    step's permission is checked before the first runs; each step is checked and planned
    just before it runs, since an earlier step changes what a later one finds. It runs inside whatever
    lock its caller holds, so its steps are applied, not performed."""

    def __init__(self, steps: list[Action], always: list[Action] | None = None):
        self.steps, self.always = steps, always or []

    def authorize(self) -> None:
        for step in self.steps + self.always:
            step.authorize()

    def describe(self) -> list[str]:
        return [line for step in self.steps for line in step.plan().lines]

    def run(self) -> list[Any]:
        results: list[Any] = []
        done = 0
        failure: BaseException | None = None
        try:
            for step in self.steps:
                step.check()
                results.append(step.apply(step.plan()))
                done += 1
        except BaseException as e:  # noqa: BLE001 - re-raised below, after the closing steps
            failure = e
        closing: list[str] = []
        for step in self.always:  # every closing step is tried, and none hides the failure that came first
            try:
                step.check()
                results.append(step.apply(step.plan()))
            except Exception as e:  # noqa: BLE001
                closing.append(f"{step.verb}: {e}")
        if failure is not None:
            if isinstance(failure, Refused):
                note = f"; then {'; '.join(closing)}" if closing else ""
                raise Refused(f"{failure} (after {done} of {len(self.steps)} steps{note})") from failure
            raise failure
        if closing:
            raise Refused(f"the work was done, but closing it failed: {'; '.join(closing)}")
        return results


class ReadOnlyAction(Action):
    """An action that changes nothing: anyone may take it, with no lock and no confirmation; `perform`
    returns what it read for the caller to print. As a step of a workflow, applying it is reading."""

    who = Anyone()
    changes = False

    def apply(self, plan: Plan) -> Any:
        return self.run()
