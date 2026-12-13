"""A staffer whose conversation is gone (audit's staff report, `gone` in staff list), and `claudestra staff
rotate`, which logs a rotation that the staffer's next start carries out, giving it a new session that keeps its
place on the staff."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pytest
import yaml

from claudestra import portable
from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.ops import audit
from claudestra.ops import trash as trash_ops
from claudestra.ops.common import log
from claudestra.runners import tmux as runner
from claudestra.schema import LaunchSettings
from claudestra.session import Session
from claudestra.vocabulary import Outcome

from conftest import HERE, HUMAN, A, B, C, Home, aged, run


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake = tmp_path / "claude"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp_path}/argv\ntrap "exit 0" INT\nwhile :; do sleep 1; done\n')
    fake.chmod(0o755)
    monkeypatch.setattr(runner, "STARTUP_WAIT", 1.0)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    yield socket, tmp_path, str(fake)
    runner.Tmux(socket).server.cmd("kill-server")


def argv(tmp: Path) -> list[str]:
    for _ in range(50):
        if (tmp / "argv").exists():
            break
        time.sleep(0.1)
    return (tmp / "argv").read_text().splitlines()


def staffer(sid: str):
    return Context.current().staffer(sid)


def pending(sid: str) -> dict | None:
    return Context.current().trust.staff_file(sid).pending_rotation


def trust_with(home: Home, scopes: dict[str, str], autostart: list[str]) -> None:
    sessions = "".join(f"  {sid}:\n    scope: {sc}\n" for sid, sc in scopes.items())
    auto = "    autostart:\n" + "".join(f"      - {s}\n" for s in autostart) if autostart else ""
    home.trust(
        f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable.machine_id()}\n{auto}"
        + (f"sessions:\n{sessions}" if sessions else "")
    )
    Context.current().refresh()


def test_a_staffer_for_this_machine_alone_with_no_transcript_is_lost(home: Home):
    """Lost: a folder here and on no other machine, no transcript, nothing running it. One that names another
    machine may live there, and one with a transcript is not lost."""
    home.folder("w")
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "alive", {HERE: "~/w"})
    home.staff_file(B, "dead", {HERE: "~/w"})
    home.staff_file(C, "visitor", {HERE: "~/w", "elsewhere": "~/w"})
    c = home.acting(HUMAN)
    assert [sf.session for sf in c.model.lost_staff] == [B]
    [error] = audit.staff(c.fs, c.model)
    assert error.subject == B and 'staff rotate "dead"' in error.detail and error.fix() is None


def test_rotate_only_logs_and_the_next_start_carries_it_out(home: Home, server):
    """Logging changes nothing but the staff file; the start that follows begins the new session with the opening
    and the brief, under the start's own rule, and the staff entry, history and folder go with it."""
    socket, tmp, claude = server
    top = home.folder("top")
    home.transcript(A, top)
    home.staff_file(A, "mgr", {HERE: "~/top"})
    home.folder("top/sub")
    old = home.staff_file(B, "spec", {HERE: "~/top/sub"})
    text = old.read_text()
    c = home.acting(HUMAN, {A: "folder"})
    c._subject = Caller("folder", A, "mgr", 1, folder=top)
    with pytest.raises(Refused, match="--prompt"):  # a session gives the brief
        staffer(B).rotate(reason="r").perform()
    with pytest.raises(Refused, match="--reason"):
        staffer(B).rotate("b").perform()
    assert "rotation is pending" in staffer(B).rotate("pick up the tests", "r").perform()
    assert pending(B).reason == "r" and pending(B).brief == "pick up the tests"
    assert pending(B).by and "T" in pending(B).logged
    assert c.trust.named("spec").session == B and not (tmp / "argv").exists()  # nothing else has changed

    plans: list[list[str]] = []
    out = Session(B).start(claude, socket).perform(lambda plan: plans.append(plan) or True)
    assert plans[0][0].startswith("carry out the rotation pending for 'spec' (r)")
    assert "started" in out
    new = c.trust.named("spec").session
    written = yaml.safe_load((home.config / "staff.d" / f"{new}.yaml").read_text())
    assert not old.exists() and {k: v for k, v in written.items() if k != "history"} == yaml.safe_load(text)
    [h] = written["history"]
    assert h["session"] == B and h["reason"] == "r" and "T" in h["rotated"]  # an exact ISO time
    prompt = "\n".join(argv(tmp)[6:])  # after --session-id, --name and --remote-control
    assert f"You are spec, a staffer claudestra has rotated: you replace session {B}" in prompt
    assert "Claude Code deleted" in prompt and "answer to mgr" in prompt and prompt.endswith("pick up the tests")


def test_logging_again_replaces_it_and_cancel_drops_it(home: Home):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "s", {HERE: "~/w"})
    home.acting(HUMAN)
    with pytest.raises(Refused, match="no rotation is pending"):
        staffer(A).rotate(cancel=True).perform()
    staffer(A).rotate("first", "one", recent_minutes=0).perform()
    plans: list[list[str]] = []
    staffer(A).rotate("second", "two", recent_minutes=0).perform(lambda plan: plans.append(plan) or True)
    assert any(line.startswith("it replaces the rotation pending since") for line in plans[0])
    assert pending(A).brief == "second"
    with pytest.raises(Refused, match="rotation is pending .* goes to the trash"):  # compacting it is wasted
        Session(A).compact("claude").perform()
    action = staffer(A).rotate(cancel=True)
    action.perform()
    assert pending(A) is None
    action.undo()  # logging and dropping can both be undone
    Context.current().refresh()
    assert pending(A).brief == "second"


def test_a_running_staffer_or_one_that_may_live_elsewhere_is_refused(home: Home, monkeypatch: pytest.MonkeyPatch):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "running", {HERE: "~/w"})
    home.staff_file(C, "visitor", {HERE: "~/w", "elsewhere": "~/w"})
    home.acting(HUMAN)
    monkeypatch.setattr(Session, "running_pid", property(lambda s: 4242 if s.id == A else None))
    with pytest.raises(Refused, match="is running .* stop it first"):
        staffer(A).rotate("b", "r").perform()
    with pytest.raises(Refused, match="may live on elsewhere"):
        staffer(C).rotate("b", "r").perform()
    assert pending(A) is None and pending(C) is None


def test_the_start_trashes_a_stopped_staffers_old_session(home: Home, server):
    socket, _, claude = server
    w = home.folder("w")
    aged(home.transcript(A, w))
    home.staff_file(A, "s", {HERE: "~/w"})
    c = home.acting(HUMAN)
    staffer(A).rotate(reason="r").perform()
    assert A in c.model.sessions  # still its own until its start
    Session(A).start(claude, socket).perform()
    new = c.trust.named("s").session
    assert A not in c.model.sessions and new != A and pending(new) is None
    [(entry, mf)] = trash_ops.entries(c.fs)
    assert mf["session_id"] == A and mf["reason"] == f"rotated to {new}" and mf["rotated_to"] == new


def test_purge_rotated_takes_the_old_sessions_rotations_trashed_and_only_those(home: Home):
    """The manifest records the session that took the place; an entry trashed before it did is known by its
    reason."""
    w = home.folder("w")
    fs = home.acting(HUMAN).fs
    for sid, kwargs in [
        (A, {"reason": f"rotated to {B}", "rotated_to": B}),
        (B, {"reason": f"rotated to {C}"}),  # trashed by 0.6.2 or earlier
        (C, {}),  # trash add
    ]:
        tr = home.transcript(sid, w)
        portable.trash_into(fs.root, sid, [("transcript", tr)], **kwargs)
    doomed = trash_ops.purgeable(fs, trash_ops.Choice(rotated=True))
    manifests = dict(trash_ops.entries(fs))
    assert sorted(manifests[e]["session_id"] for e in doomed) == [A, B]


def test_rotating_a_manager_moves_its_scope_and_autostart_at_autostart_and_its_staffers_follow(
    home: Home, server, as_him
):
    """A device scope may not log a manager's rotation, nor may the manager itself; the user's is carried out by
    the login's `claudestra autostart`."""
    socket, _, claude = server
    top = home.folder("top")
    home.staff_file(A, "mgr", {HERE: "~/top"})  # lost
    home.folder("top/sub")
    home.transcript(B, home.folder("top/sub"))
    home.staff_file(B, "spec", {HERE: "~/top/sub"})
    dev = "dddddddd-4444-4444-8444-444444444444"
    home.transcript(dev, home.folder("d"))
    home.staff_file(dev, "dev", {HERE: "~/d"})
    c = home.acting(HUMAN)
    trust_with(home, {A: "folder", dev: "device"}, [A])
    c._subject = Caller("device", dev, "dev", 1)
    with pytest.raises(Refused, match="may not run rotate a staffer"):  # a device scope, over a manager
        staffer(A).rotate("b", "r").perform()
    c._subject = Caller("folder", A, "mgr", 1, folder=top)
    with pytest.raises(Refused, match="itself"):
        staffer(A).rotate("b", "r").perform()
    c._subject = HUMAN
    staffer(A).rotate(reason="r").perform()
    r = run(app, [*home.cli_args(), "autostart", "--claude", claude, "--socket", socket, "-y"])
    assert r.exit_code == 0, r.output
    c.refresh()
    new = c.trust.named("mgr").session
    assert new != A and c.trust.scope(new) == "folder" and c.trust.autostart(HERE) == [new]
    assert A not in c.trust.scopes
    assert [m.session for m in c.trust.managers_over(c.trust.staff_file(B), c.model.sessions)] == [new]


def test_a_specialist_that_starts_at_login_is_the_users_to_rotate(home: Home):
    top = home.folder("top")
    home.transcript(A, top)
    home.staff_file(A, "mgr", {HERE: "~/top"})
    home.folder("top/sub")
    home.staff_file(B, "spec", {HERE: "~/top/sub"})
    c = home.acting(HUMAN)
    trust_with(home, {A: "folder"}, [B])
    c._subject = Caller("folder", A, "mgr", 1, folder=top)
    with pytest.raises(Refused, match="rotate a staffer in trust.yaml needs one of: user"):
        staffer(B).rotate("b", "r").perform()


def test_a_failed_start_puts_everything_back_and_leaves_the_rotation_pending(home: Home, server):
    socket, _, _ = server
    w = home.folder("w")
    tr = aged(home.transcript(A, w))
    old = home.staff_file(A, "s", {HERE: "~/w"})
    c = home.acting(HUMAN)
    trust_with(home, {A: "folder"}, [A])
    staffer(A).rotate(reason="r").perform()
    before = (home.config / "trust.yaml").read_text()
    with pytest.raises(Refused, match="claude is not at"):
        Session(A).start("/nowhere/claude", socket).perform()
    c.refresh()
    assert old.exists() and [sf.session for sf in c.trust.staff] == [A] and pending(A).reason == "r"
    assert (home.config / "trust.yaml").read_text() == before and tr.exists()
    assert not trash_ops.entries(c.fs)


def test_every_plan_names_the_session_its_start_begins(home: Home, server):
    """The new session's ID is chosen when the rotation is logged, so a plan shown and declined, a later plan and
    the start itself all name the session that is begun."""
    socket, tmp, claude = server
    aged(home.transcript(A, home.folder("w")))
    home.staff_file(A, "s", {HERE: "~/w"})
    c = home.acting(HUMAN)
    plans: list[list[str]] = []
    staffer(A).rotate(reason="r").perform(lambda plan: plans.append(plan) or True)
    chosen = pending(A).session
    assert f"a new session {chosen} begun" in plans[0][0]
    Session(A).start(claude, socket).perform(lambda plan: plans.append(plan) and False)  # declined
    out = Session(A).start(claude, socket).perform(lambda plan: plans.append(plan) or True)
    assert all(any(f"{A}.yaml to {chosen}.yaml" in line for line in plan) for plan in plans[1:])
    assert c.trust.named("s").session == chosen and out.endswith(f"session {chosen}")
    assert argv(tmp)[:2] == ["--session-id", chosen]


def test_a_session_claudestra_stopped_after_its_last_write_is_not_held_back_as_recent(home: Home):
    """A stop's records turn writes the transcript just before the stop, so the recent-write guard, there for a
    session that crashed or is open elsewhere, stands aside when claudestra's log shows it stopped after that."""
    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "s", {HERE: "~/w"})
    home.acting(HUMAN)
    with pytest.raises(Refused, match="written 0 min ago"):
        staffer(A).rotate(reason="r").perform()
    log(HUMAN, "start", A, "exited    s at once", Outcome.EXITED)  # not a stop, whatever its words
    with pytest.raises(Refused, match="written 0 min ago"):
        staffer(A).rotate(reason="r").perform()
    log(HUMAN, "stop", A, "stopped   s", Outcome.STOPPED)
    staffer(A).rotate(reason="r").perform()
    assert pending(A).reason == "r"
    staffer(A).rotate(cancel=True).perform()
    tr.write_text(tr.read_text())  # written again after the stop: it may be open somewhere
    os.utime(tr, (time.time() + 2, time.time() + 2))
    Context.current().refresh()
    with pytest.raises(Refused, match="min ago"):
        staffer(A).rotate(reason="r").perform()


def test_a_rotation_may_begin_its_new_session_on_another_model(home: Home, server):
    """The model is logged with the rotation and given to the new session; a resumed one keeps its own."""
    socket, tmp, claude = server
    aged(home.transcript(A, home.folder("w")))
    home.staff_file(A, "s", {HERE: "~/w"})
    home.acting(HUMAN)
    plans: list[list[str]] = []
    staffer(A).rotate(reason="r", settings=LaunchSettings(model="claude-fable-5-2")).perform(
        lambda plan: plans.append(plan) or True
    )
    assert pending(A).launch.model == "claude-fable-5-2" and plans[0][0].endswith(", on claude-fable-5-2")
    Session(A).start(claude, socket).perform()
    assert argv(tmp)[6:8] == ["--model", "claude-fable-5-2"]
