"""What every action shares (docs/architecture.md §5): `perform` is the base class's alone, its preamble comes
first, a plan is data and what runs is the plan that was shown, and each change is logged once, under its verb."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from pathlib import Path

import pytest

from claudestra import actions
from claudestra.actions.base import PLAN_CHANGED, Action, ReadOnlyAction
from claudestra.actions.install_guard import InstallGuard
from claudestra.actions.machine import ChangeMachine
from claudestra.actions.permissions_change import ChangePermissions
from claudestra.actions.preferences_set import SetPreference
from claudestra.actions.session_rename import Rename
from claudestra.actions.staff_autostart import StaffAutostart
from claudestra.actions.staff_describe import Describe
from claudestra.actions.staff_dismiss import Dismiss
from claudestra.actions.staff_hire import Hire
from claudestra.actions.staff_scope import StaffScope
from claudestra.actions.tags import Changed, Tags
from claudestra.actions.trash_add import Trash
from claudestra.errors import Refused
from claudestra.ops import guard
from claudestra.ops import staff as staff_ops
from claudestra.ops.common import read_log
from claudestra.plan import Plan
from claudestra.session import Session, Staffer
from claudestra.vocabulary import Outcome, RuleName, Scope

from conftest import HERE, HUMAN, A, B, Home, aged


def every_action() -> list[type[Action]]:
    """Every action class there is, the ones a module of `actions/` defines included."""
    for module in pkgutil.iter_modules(actions.__path__):
        importlib.import_module(f"{actions.__name__}.{module.name}")
    found, todo = [], [Action]
    while todo:
        cls = todo.pop()
        found.append(cls)
        todo += cls.__subclasses__()
    return found


def test_perform_is_the_base_classes_alone():
    assert [cls.__name__ for cls in every_action() if cls is not Action and "perform" in vars(cls)] == []
    with pytest.raises(TypeError, match="overrides perform"):

        class Own(ReadOnlyAction):
            def perform(self, go_ahead=None):
                return None


def test_every_changing_action_says_what_it_plans_and_how_it_is_applied():
    changing = [cls for cls in every_action() if "verb" in vars(cls) and cls.changes]
    assert changing and all(cls.plan is not Action.plan and cls.apply is not Action.apply for cls in changing)


@pytest.fixture
def staffed(home: Home) -> Home:
    """A staffer `one` in ~/w, a session off the staff beside it, and the user calling."""
    aged(home.transcript(A, home.folder("w")))
    aged(home.transcript(B, home.folder("w")))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.acting(HUMAN)
    return home


# One way to take each kind of change that needs no running session, by its verb.
CHANGES: dict[str, Callable[[Home], Action]] = {
    "machine": lambda home: ChangeMachine(add=True, host="far", home=Path("/home/far"), machine_id="abc"),
    "staff scope": lambda home: StaffScope(A, scope=Scope.FOLDER),
    "staff autostart": lambda home: StaffAutostart(A, add=True),
    "tags": lambda home: Tags(home.folder("w"), Changed(add=["no-trash"])),
    "permissions": lambda home: ChangePermissions(mode="deny", name=RuleName("session stop"), who="manager"),
    "preferences set": lambda home: SetPreference("compact-when", value="every-stop"),
    "staff describe": lambda home: Describe(Staffer(A), description="something else"),
    "staff dismiss": lambda home: Dismiss(Staffer(A)),
    "staff hire": lambda home: Hire(Session(B), name="two", description="the second"),
    "session rename": lambda home: Rename(Session(B), name="renamed"),
    "trash add": lambda home: Trash(Session(B), recent_minutes=0),
}


@pytest.mark.parametrize("verb", CHANGES)
def test_a_change_is_logged_once_under_its_verb(verb: str, staffed: Home):
    action = CHANGES[verb](staffed)
    assert action.verb == verb
    action.perform()
    [entry] = read_log()
    assert entry.action == verb and entry.caller == HUMAN.describe() and entry.detail and entry.at


def test_a_plan_declined_and_a_plan_that_changes_nothing_are_not_logged(staffed: Home, monkeypatch):
    monkeypatch.setattr(guard, "MANAGED", staffed.root / "etc")
    assert Describe(Staffer(A), description="something else").perform(lambda plan: False) is None
    assert read_log() == []
    InstallGuard().perform()
    [entry] = read_log()
    assert entry.action == "install guard" and entry.caller == ""  # it asks nothing of who calls
    shown: list[Plan] = []
    InstallGuard().perform(lambda plan: shown.append(plan) or True)
    assert not shown[0].changes and len(read_log()) == 1  # in place already


def test_a_change_that_fails_is_logged_as_failed(staffed: Home, monkeypatch):
    def full(*args) -> None:
        raise Refused("the disk is full")

    monkeypatch.setattr(staff_ops, "set_description", full)
    with pytest.raises(Refused, match="disk is full"):
        Describe(Staffer(A), description="something else").perform()
    [entry] = read_log()
    assert (entry.action, entry.subject, entry.outcome) == ("staff describe", A, Outcome.FAILED)
    assert "the disk is full" in entry.detail


def test_what_runs_is_the_plan_that_was_shown(staffed: Home):
    """A plan is a value: made twice from the same disk it is the same plan, and one made inside the lock that
    differs from the one shown is refused, with nothing done."""
    first, second = (
        Describe(Staffer(A), description="something else"),
        Describe(Staffer(A), description="something else"),
    )
    assert first.plan() == second.plan() and first.plan().changes
    file = Staffer(A).staff_file.file

    def meanwhile(plan: Plan) -> bool:
        staff_ops.set_description(file, "changed while the plan was shown")
        return True

    with pytest.raises(Refused, match=PLAN_CHANGED):
        Describe(Staffer(A), description="something else").perform(meanwhile)
    staffed.context()
    assert Staffer(A).staff_file.description == "changed while the plan was shown" and read_log() == []


def test_the_preamble_is_the_first_step_of_every_change(home: Home, monkeypatch):
    """A machine trust.yaml does not describe is refused by the action itself, whoever constructs it; the action
    that describes the machine, and the guard, are taken all the same."""
    monkeypatch.setattr(guard, "MANAGED", home.root / "etc")
    aged(home.transcript(A, home.folder("w")))
    home.caller = HUMAN
    home.context()
    with pytest.raises(Refused, match="does not match trust.yaml"):
        Rename(Session(A), name="new").perform()
    InstallGuard().perform()
    ChangeMachine(add=True).perform()
    Rename(Session(A), name="new").perform()
    assert Session(A).name == "new"
