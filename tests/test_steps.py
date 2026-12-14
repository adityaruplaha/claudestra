"""How an action made of several pieces of work runs them (actions/steps.py), the lock it holds while it does
(lock.py), and the cases with rules of their own an action declares (actions/permissions.py)."""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from claudestra.actions import permissions as perm
from claudestra.actions.permissions_change import ChangePermissions
from claudestra.actions.session_compact import Compact
from claudestra.actions.session_move import Move
from claudestra.actions.session_start import Start
from claudestra.actions.session_stop import Stop
from claudestra.actions.staff_rotate import CancelRotation, Rotate
from claudestra.actions.staff_scope import StaffScope
from claudestra.actions.steps import Step, Steps, Wait
from claudestra.actions.tags import Changed, Exactly, Tags
from claudestra.actions.trash_add import Trash
from claudestra.caller import Caller
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.lock import Lock
from claudestra.ops.common import Undo
from claudestra.plan import Plan
from claudestra.runners import Running
from claudestra.runners import tmux as runner
from claudestra.session import Session, Staffer
from claudestra.vocabulary import Case, Outcome, RuleName, Scope

from conftest import HERE, HUMAN, A, B, C, Home, aged

needs_tmux = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")

HOLD = """
import sys, time
from pathlib import Path
from claudestra.lock import Lock
with Lock(Path(sys.argv[1])).held("session start, by the user, at a terminal"):
    print("held", flush=True)
    time.sleep(float(sys.argv[2]))
"""


def holding(home: Home, seconds: float) -> subprocess.Popen:
    """Another claudestra, holding the lock for `seconds`; it has the lock once this returns."""
    other = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(home.paths.state), str(seconds)], stdout=subprocess.PIPE, text=True
    )
    assert other.stdout.readline() == "held\n"
    return other


def staffed(home: Home) -> None:
    """B a manager over ~/w, C a specialist under it; the user acting."""
    home.transcript(B, home.folder("w"))
    home.staff_file(B, "mgr", {HERE: "~/w"})
    home.transcript(C, home.folder("w/sub"))
    home.staff_file(C, "spec", {HERE: "~/w/sub"})
    home.acting(HUMAN)
    StaffScope(B, Scope.FOLDER).perform()


# --- the lock -----------------------------------------------------------------------------------------


def test_a_second_claudestra_waits_for_the_lock_and_is_refused_naming_who_holds_it(home: Home):
    staffed(home)
    other = holding(home, 30)
    try:
        with pytest.raises(
            Refused, match=r"another claudestra .* \(session start, by the user, at a terminal, pid \d+\)"
        ):
            Tags(C, Changed(add=["no-purge"])).perform()
    finally:
        other.kill()
        other.wait()
    Tags(C, Changed(add=["no-purge"])).perform()  # a holder that died left nothing held


def test_a_change_goes_ahead_once_the_lock_it_waited_for_is_let_go(home: Home):
    staffed(home)
    home.lock = Lock(home.paths.state, wait=10)
    home.acting(HUMAN)
    other = holding(home, 0.3)
    Tags(C, Changed(add=["no-purge"])).perform()
    assert other.wait() == 0 and "no-purge" in Context.current().trust.session_tags[C]


class Noting(Step):
    """A step that notes whether another claudestra could take the lock while it ran, and what it read."""

    def __init__(self, seen: list, waits: bool):
        self.seen, self.waits = seen, waits

    def plan(self) -> Plan:
        return Plan.of(["note"])

    def apply(self, plan: Plan, undo: Undo) -> None:
        c = Context.current()
        try:
            with Lock(c.paths.state, wait=0).held("another"):
                free = True
        except Refused:
            free = False
        if self.waits:  # what another claudestra does while this one waits
            (c.paths.config / "staff.d" / f"{C}.yaml").unlink()
        self.seen.append((free, C in {f.session for f in c.trust.staff}))


def test_a_step_that_waits_lets_the_lock_go_and_the_next_reads_the_disk_again(home: Home):
    staffed(home)
    c = Context.current()
    seen: list[tuple[bool, bool]] = []
    with c.lock.held("a test"):
        Steps([Noting(seen, False), Noting(seen, True), Noting(seen, False)]).run(Undo())
    # Held for the first; free during the wait; held again after it, with what changed meanwhile read.
    assert seen == [(False, True), (True, True), (False, False)]


def test_steps_stop_at_the_first_that_fails_and_one_left_in_place_says_how_far_it_got(home: Home):
    home.acting(HUMAN)
    seen: list = []
    never = Wait("what never comes", lambda: False, 0.1)
    with pytest.raises(Refused, match=r"gave up waiting 0.1s for what never comes \(after 1 of 3 steps\)"):
        Steps([Noting(seen, False), never, Noting(seen, False)], partial=True).run(Undo())
    assert len(seen) == 1
    with pytest.raises(Refused, match="what never comes$"):
        Steps([never]).run(Undo())


# --- cases with rules of their own ---------------------------------------------------------------------


def test_a_case_is_declared_on_its_action_with_its_name_what_it_covers_and_its_condition():
    rules, cases = perm.matrix(), perm.cases()
    assert {name: (case.command, case.case) for name, case in cases.items()} == {
        RuleName("session start", Case.AUTOSTART): ("session start", Case.AUTOSTART),
        RuleName("staff rotate", Case.SCOPED_STAFFER): ("staff rotate", Case.SCOPED_STAFFER),
        RuleName("trash purge", Case.MOVED_COPIES): ("trash purge", Case.MOVED_COPIES),
        RuleName("trash purge", Case.ROTATED_SESSIONS): ("trash purge", Case.ROTATED_SESSIONS),
        RuleName("trash restore", Case.OWN_FOLDER): ("trash restore", Case.OWN_FOLDER),
    }
    names = list(rules)
    for name, case in cases.items():
        command = RuleName(case.command)
        assert rules[name] is case.rule and command in rules and case.about
        assert names.index(command) < names.index(name)  # listed after its command,
        assert all(n.command == case.command for n in names[names.index(command) : names.index(name)])  # under it
        assert case.when.__name__ != "<lambda>"  # a condition has a name
        assert any(case in cls.cases and cls.verb == case.command for cls in perm.ruled())


def test_rotating_a_staffer_with_a_scope_follows_its_case_to_log_a_rotation_and_to_drop_one(home: Home):
    """A specialist is its manager's to rotate; once it holds a scope, logging its rotation and dropping it follow
    `staff rotate (scoped staffer)`, the user's."""
    staffed(home)
    manager = Caller("folder", B, "mgr", 1, folder=home.folder("w"))
    home.acting(manager)
    Rotate(Staffer(C), prompt="b", reason="r", recent_minutes=0).perform()
    assert Staffer(C).staff_file.pending_rotation is not None
    home.acting(HUMAN)
    StaffScope(C, Scope.FOLDER).perform()
    home.acting(manager)
    for action in (Rotate(Staffer(C), prompt="b", reason="r", recent_minutes=0), CancelRotation(Staffer(C))):
        with pytest.raises(Refused, match=r"staff rotate \(scoped staffer\) needs one of: user"):
            action.perform()


def test_typing_compact_into_a_session_started_to_be_compacted_is_authorized_as_typing(home: Home):
    """A stopped session is compacted by typing where its plugin does not answer, so whoever may not type into it
    is refused before it is started."""
    staffed(home)
    ChangePermissions("deny", RuleName("session type"), "manager").perform()
    home.acting(Caller("folder", B, "mgr", 1, folder=home.folder("w")))
    with pytest.raises(Refused, match="may not run session type"):
        Compact(Session(C)).authorize()


# --- tags, as the set to be left with -----------------------------------------------------------------


def test_setting_tags_leaves_exactly_those_given_whatever_it_had(home: Home):
    staffed(home)
    Tags(C, Changed(add=["no-purge", "no-trash"])).perform()
    Tags(C, Exactly(frozenset({"no-trash", "machine-bound"}))).perform()
    assert Context.current().trust.session_tags[C] == {"no-trash", "machine-bound"}

    def meanwhile(plan: Plan) -> bool:  # another change, made while this one is decided
        Tags(C, Changed(remove=["machine-bound"])).perform()
        return True

    with pytest.raises(Refused, match="something changed while you were deciding"):
        Tags(C, Exactly(frozenset({"no-purge"}))).perform(meanwhile)
    Tags(C, Exactly(frozenset({"no-purge"}))).perform()
    assert Context.current().trust.session_tags[C] == {"no-purge"}


# --- a session that is starting -----------------------------------------------------------------------


@needs_tmux
def test_a_session_whose_start_waits_for_it_to_come_up_is_not_trashed_or_moved(
    home: Home, server, monkeypatch: pytest.MonkeyPatch
):
    """While a start waits for the session file the lock is free and the session has no session file, but it is
    alive in its window, so what would take its files from under it is refused as for one that runs."""
    aged(home.transcript(A, home.folder("w")))
    home.acting(HUMAN)
    refused: list[str] = []
    come_up = runner.started

    def meanwhile(fs, tmux, how):
        for other in (Trash(Session(A), recent_minutes=0), Move(Session(A), dest=home.folder("x"))):
            with pytest.raises(Refused) as e:
                other.perform()
            refused.append(str(e.value))
        return come_up(fs, tmux, how)

    monkeypatch.setattr(runner, "started", meanwhile)
    assert Start(Session(A)).perform().kind is Outcome.UNCONFIRMED
    assert len(refused) == 2 and all("is starting in claudestra's tmux" in why for why in refused)
    assert Session(A).here and Session(A).folder == home.folder("w")
    assert isinstance(Start(Session(A)).perform(), Running)  # a second start finds it in its window
    Stop(Session(A), force=True).perform()
    Trash(Session(A), recent_minutes=0).perform()  # stopped, it is trashed as any other
    assert not Session(A).here
