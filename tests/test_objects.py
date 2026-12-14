"""The context, sessions and the reading actions (docs/architecture.md §4, §5)."""

from __future__ import annotations

import json

import pytest

from claudestra.actions.audit import Audit
from claudestra.actions.session_list import List
from claudestra.actions.session_show import Show
from claudestra.actions.session_summary import Summary
from claudestra.actions.whoami import Whoami
from claudestra.caller import Caller
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.session import Session, Staffer

from conftest import HERE, HUMAN, A, B, C, Home


def test_a_context_is_the_current_one_while_it_is_active(home: Home):
    first = home.context()
    assert Context.current() is first
    inner = home.context()
    with inner.active():
        assert Context.current() is inner is not first
        with first.active():
            assert Context.current() is first
        assert Context.current() is inner  # the one before is put back


def test_a_session_reads_through_the_context(home: Home):
    home.transcript(A, home.folder("top"))
    home.transcript(B, home.folder("top/sub"))
    home.staff_file(A, "mgr", {HERE: "~/top"})
    home.staff_file(B, "inner", {HERE: "~/top/sub"})
    home.staff_file(C, "far", {"elsewhere": "~/x"})
    home.trust(f"sessions:\n  {A}:\n    scope: folder\n")
    c = home.context()
    inner, mgr, far = Staffer.find("inner"), Staffer.find(A[:8]), Staffer.find("far")
    assert type(Session.find("inner")) is Session and Session.find("inner") == inner  # a session, whoever asks
    assert (
        inner == Session.find(B[:8])
        and inner.here
        and inner.state == "stopped"
        and inner.folder == home.folder("top/sub")
    )
    assert inner.managers == [mgr] and inner.managed_by == "mgr" and mgr.scope == "folder"
    assert not far.here and far.staff_name == "far" and far.state == "not on this machine"
    assert Session.find("far").on_staff and sorted(sf.session for sf in c.trust.staff) == [A, B, C]
    with pytest.raises(Refused, match="no session matches"):
        Session.find("nothing-like-it")
    assert inner.running_pid is None and far.stores is None
    assert {label.split("/")[-1] for label, _ in inner.stores.items} == {f"{B}.jsonl"}
    (home.config / "staff.d" / f"{B}.yaml").unlink()  # dismissed by hand: what it read is refused from now on
    c.refresh()
    assert not inner.on_staff
    with pytest.raises(Refused, match="no longer on the staff"):
        _ = inner.staff_name
    with pytest.raises(Refused, match="not on the staff"):
        Staffer.find(B)


def test_restricted_under_claude_with_every_claude_in_the_chain(home: Home):
    """Two Claude processes in the chain: both are reported, nearest first, and the nearest is the subject."""
    home.fake_proc(
        [
            (40, 30, "zsh", "/usr/bin/zsh"),
            (30, 20, "claude", "/opt/claude-code/bin/claude"),
            (20, 10, "zsh", "/usr/bin/zsh"),
            (10, 1, "claude", "/usr/bin/claude"),
        ]
    )
    sess = home.home / ".claude" / "sessions"
    sess.mkdir(parents=True, exist_ok=True)
    for pid, sid, name in ((30, A, "inner"), (10, B, "outer")):
        (sess / f"{pid}.json").write_text(
            json.dumps(
                {"pid": pid, "sessionId": sid, "procStart": str(1000 + pid), "kind": "interactive", "name": name}
            )
        )
    c = home.context(proc=home.home / "proc", parent=40)
    assert c.restricted
    assert [p.session_id for p in c.chain] == [A, B]
    assert [(p.depth, p.proc.pid, p.session_name) for p in c.chain] == [(2, 30, "inner"), (4, 10, "outer")]
    assert c.chain[0].describe().startswith("depth 2: pid 30, /opt/claude-code/bin/claude, session " + A)


def test_not_restricted_without_claude(home: Home):
    home.fake_proc([(40, 1, "bash", "/usr/bin/bash")])
    c = home.context(proc=home.home / "proc", parent=40)
    assert not c.restricted and c.chain == []


def test_reading_actions(home: Home):
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.staff_file(C, "far", {HERE: "~/x"})
    home.acting(HUMAN)  # summary asks who is reading
    listing = List().perform()
    assert [s.id for s in listing.sessions] == [A, B]  # every session here, staffers first
    assert listing.total == 2 and listing.running == 0
    with pytest.raises(Refused, match="no such report"):
        Audit(["nonsense"]).perform()
    assert set(Audit(["orphans"]).perform()) == {"orphans"}
    assert Show(Session(A)).perform()["staffer"] == "one"
    assert Summary(Session(A)).perform().typed == ["hello"]


def test_whoami_reports_restriction_and_reach(home: Home):
    home.fake_proc([(40, 30, "zsh", "/usr/bin/zsh"), (30, 1, "claude", "/opt/claude-code/bin/claude")])
    sess = home.home / ".claude" / "sessions"
    sess.mkdir(parents=True, exist_ok=True)
    (sess / "30.json").write_text(
        json.dumps({"pid": 30, "sessionId": A, "procStart": "1030", "kind": "interactive", "name": "mgr"})
    )
    home.transcript(A, home.folder("top"))
    home.transcript(B, home.folder("top/sub"))
    home.staff_file(A, "mgr", {HERE: "~/top"})
    home.staff_file(B, "inner", {HERE: "~/top/sub"})
    home.trust(f"sessions:\n  {A}:\n    scope: folder\n")
    home.context(proc=home.home / "proc", parent=40)
    me = Whoami().perform()
    assert me.restricted and me.subject.kind == "folder" and me.subject.session == A
    assert [p.session_id for p in me.chain] == [A]
    assert me.managed_by == "the user (no device-scope manager on this machine)"


@pytest.mark.parametrize(
    "scope, folders, expected",
    [
        ("folder", {HERE: "~/top"}, "(mgr), folder scope over ~/top"),
        ("device", {HERE: "~/top"}, "(mgr), device scope on this machine"),
        ("device", {"other-host": "~/top"}, "(mgr), device scope on other-host"),
        (None, {HERE: "~/top"}, "(mgr), a specialist (no scope), on this machine"),
        ("unregistered", {}, "(from-pid-file), not on the staff, so no scope"),
    ],
)
def test_caller_line_names_the_staffer_and_its_reach(home: Home, scope, folders, expected):
    home.fake_proc([(40, 30, "zsh", "/usr/bin/zsh"), (30, 1, "claude", "/opt/claude-code/bin/claude")])
    sess = home.home / ".claude" / "sessions"
    sess.mkdir(parents=True, exist_ok=True)
    (sess / "30.json").write_text(
        json.dumps({"pid": 30, "sessionId": A, "procStart": "1030", "kind": "interactive", "name": "from-pid-file"})
    )
    home.transcript(A, home.folder("top"))
    if scope != "unregistered":
        home.staff_file(A, "mgr", folders)
    if scope in ("folder", "device"):
        home.trust(f"sessions:\n  {A}:\n    scope: {scope}\n")
    c = home.context(proc=home.home / "proc", parent=40)
    assert c.restricted
    assert c.caller_line() == f"caller: session {A} {expected}"


def test_caller_line_without_a_session_file(home: Home):
    home.fake_proc([(40, 30, "zsh", "/usr/bin/zsh"), (30, 1, "claude", "/opt/claude-code/bin/claude")])
    c = home.context(proc=home.home / "proc", parent=40)
    assert c.caller_line() == "caller: a Claude process (pid 30) with no session file, so no session can be named"


def test_the_subject_is_read_again_with_the_config(home: Home):
    """Who the caller is depends on trust.yaml, so a scope given since the last read is the caller's at the next."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    c = home.acting(Caller("unscoped", A, "one"))
    assert c.subject.kind == "unscoped"
    home.this_machine({A: "device"})
    assert c.subject.kind == "unscoped"  # one command sees one caller, until it reads the files again
    c.refresh()
    assert c.subject.kind == "device"
