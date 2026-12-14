"""`claudestra session spawn`: a new session begun under an ID claudestra chooses, with its name and first prompt,
hired with --staff; who may spawn where."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import yaml

from claudestra.actions.session_spawn import Spawn
from claudestra.caller import Caller
from claudestra.errors import Refused
from claudestra.runners import sentence
from claudestra.schema import LaunchSettings

from conftest import HERE, HUMAN, A, Home, argv


def test_it_begins_a_session_under_a_chosen_id_with_its_name_and_prompt(home: Home, server):
    tmp, claude = server
    home.acting(HUMAN)
    s = Spawn(home.folder("w"), "look", "helper")
    assert "started" in sentence(s.perform().start)
    assert argv(tmp) == ["--session-id", s.session.id, "--name", "helper", "--remote-control", "helper", "look"]
    w = home.tmux.window(s.session.id)  # found by the ID it holds, and showing the name
    assert w and w.name == "helper" and w.session == s.session.id
    assert not list((home.config / "staff.d").iterdir())


def test_it_begins_on_the_model_given(home: Home, server):
    tmp, claude = server
    home.acting(HUMAN)
    s = Spawn(home.folder("w"), "look", "helper", settings=LaunchSettings(model="claude-fable-5-2"))
    assert "started" in sentence(s.perform().start)
    assert argv(tmp)[6:] == ["--model", "claude-fable-5-2", "look"]


def test_it_begins_at_the_effort_given(home: Home, server):
    tmp, claude = server
    home.acting(HUMAN)
    settings = LaunchSettings(model="claude-fable-5-2", effort="xhigh")
    Spawn(home.folder("w"), "look", "helper", settings=settings).perform()
    assert argv(tmp)[6:] == ["--model", "claude-fable-5-2", "--effort", "xhigh", "look"]
    with pytest.raises(ValueError, match="effort"):
        LaunchSettings(effort="utmost")


def test_staff_hires_it_first_by_hirings_rules_and_needs_a_name_a_description_and_a_brief(home: Home, server):
    tmp, claude = server
    home.acting(HUMAN)
    with pytest.raises(Refused, match="--name"):
        Spawn(home.folder("w"), "brief", staff=True, description="d").perform()
    with pytest.raises(Refused, match="--prompt"):
        Spawn(home.folder("w"), None, "s", True, "d").perform()
    with pytest.raises(Refused, match="add --staff"):
        Spawn(home.folder("w"), "brief", "s", False, "d").perform()
    s = Spawn(home.folder("w"), "brief", "s", True, "works on w")
    s.perform()
    staff = yaml.safe_load((home.config / "staff.d" / f"{s.session.id}.yaml").read_text())
    assert staff["name"] == "s" and staff["folder"] == {HERE: "~/w"} and staff["description"] == "works on w"
    again = Spawn(home.folder("w"), "brief", "s", True, "d")  # hiring's own rules hold for a spawn
    with pytest.raises(Refused, match="already named 's'"):
        again.perform()
    assert not (home.config / "staff.d" / f"{again.session.id}.yaml").exists()


def test_a_failed_start_takes_the_staff_file_back(home: Home, server):
    home.claude = "/nowhere/claude"
    home.acting(HUMAN)
    s = Spawn(home.folder("w"), "brief", "s", True, "d")
    with pytest.raises(Refused, match="claude is not at"):
        s.perform()
    assert not (home.config / "staff.d" / f"{s.session.id}.yaml").exists()


def test_who_may_spawn_where(home: Home, server):
    _, claude = server
    top, loose = home.folder("top"), home.folder("loose")
    home.transcript(A, top)
    home.staff_file(A, "mgr", {HERE: "~/top"})
    mgr = Caller("folder", A, "mgr", 1, folder=top)
    dev = Caller("device", "eeeeeeee-5555-4555-8555-555555555555", "dev", 1)
    spec = Caller("unscoped", "ffffffff-6666-4666-8666-666666666666", "spec", 1)

    home.acting(HUMAN, {A: "folder", dev.session: "device"})

    def spawn(who: Caller, folder: Path, staff: bool = False) -> None:
        home.acting(who)
        s = Spawn(folder, "brief", f"n{uuid.uuid4().hex[:6]}", staff, "d")
        s.check()
        s.authorize()

    spawn(mgr, home.folder("top/sub"), staff=True)  # inside its own folder
    with pytest.raises(Refused, match="may not run session spawn"):
        spawn(mgr, loose)
    spawn(dev, loose, staff=True)  # anywhere; no manager holds it
    with pytest.raises(Refused, match="'mgr' manages .*ask it by message"):  # its manager spawns there
        spawn(dev, home.folder("top/sub"))
    home.acting(dev)
    with pytest.raises(Refused, match="always a staffer"):  # a session's spawn is always hired
        Spawn(loose, "b", None, False, None).check()
    with pytest.raises(Refused, match="may not run session spawn"):
        spawn(spec, loose)


def test_peek_shows_a_running_sessions_screen_and_wait_returns_once_it_is_done(home: Home, server):
    from claudestra.actions.session_peek import Peek
    from claudestra.actions.session_wait_idle import WaitIdle
    from claudestra.session import Session

    _, claude = server
    home.acting(HUMAN)
    s = Spawn(home.folder("w"), "look", "helper")
    s.perform()
    home.keys(home.tmux.window(s.session.id).id, "echo hello-from-the-pane", "Enter")
    assert isinstance(Peek(s.session, 10).perform(), list)
    with pytest.raises(Refused, match="not running in claudestra's tmux"):
        Peek(Session(A), 10).perform()
    assert WaitIdle([Session(A)], 1).perform() == {A: "stopped"}  # a stopped session is done
