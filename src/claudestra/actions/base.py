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
from typing import Any, ClassVar

from .. import checks
from ..caller import Caller
from ..context import Context
from ..errors import Refused
from ..ops.common import Logged, write_log
from ..paths import CONFIG_ENV
from ..plan import Did, Plan
from ..trust import machine_problem
from ..vocabulary import Kind, Outcome, RuleName
from .permissions import Anyone, CaseRule, Rule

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
    # The cases of its command with rules of their own, each applied in place of `who` where its condition holds
    # (permissions.py)
    cases: ClassVar[tuple[CaseRule, ...]] = ()
    reversible: ClassVar[bool] = False  # True: taken as a part of another action, it can be put back, by undo()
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
        """Refuse, saying why, unless its rule lets the subject take it: the rule of the first of its cases whose
        condition holds, and otherwise `who`."""
        for case in self.cases:
            if case.applies(self):
                case.require(self)
                return
        self.who.require(self, RuleName(self.verb))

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
        """Put back what `apply` did, for the action it was a part of, where a later part failed."""
        raise NotImplementedError(f"{self.verb} cannot be undone")

    # --- performing it: what every action shares --------------------------------------------

    def perform(self, go_ahead: Callable[[Plan], bool] = lambda plan: True) -> Any:
        """Check, authorize and plan it; ask `go_ahead` with the plan (False for a dry run or a no); then, inside
        the lock, check, authorize and plan again from a fresh read of the disk, refuse if the plan is not the
        one that was shown, apply it, and log it, unless its plan held no change. Returns what `apply` returns, or
        None if it did not run. An action that changes nothing is only checked, authorized and run, and returns
        what it read. The lock is held throughout but for the steps of `apply` that wait on another process
        (steps.py), each of which lets it go for its wait."""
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
        holder = f"{self.verb}, by {self.subject.describe()}" if self.asks_who else self.verb
        with c.lock.held(holder) if self.locks else contextlib.nullcontext():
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


class ReadOnlyAction(Action):
    """An action that changes nothing: anyone may take it, with no lock and no confirmation; `perform`
    returns what it read for the caller to print."""

    who = Anyone()
    changes = False
