"""`claudestra setup`, the first-run walk-through, with its questions answered as each test says; and the
`preferences` command. Everything it installs goes into the fixture home: the login unit and systemctl are
conftest's stand-ins, and the XDG folders are the fixture home's."""

from __future__ import annotations

from pathlib import Path

import pytest

from claudestra import config
from claudestra.caller import Caller
from claudestra.cli import app, select
from claudestra.context import Context
from claudestra.ops import completion, guard, unit
from claudestra.ops import preferences as prefs
from claudestra.preferences import PREFERENCES, Text

from conftest import HERE, A, Home, Scripted, run

MANAGER = "Which session manages"


@pytest.fixture
def terminal(home: Home, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Scripted:
    """The user at a terminal in zsh, with claude on PATH, saying yes to every step, pressing Enter at every text
    question but the free-text preferences, which a person types an answer to, and taking the first of every
    list but the one a test answers for itself (`managed_by`)."""
    monkeypatch.setattr(guard, "MANAGED", tmp_path / "etc")
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setattr(unit.shutil, "which", lambda name: f"/opt/bin/{name}")
    home.claude = "/opt/bin/claude"
    free = [p.question for p in PREFERENCES.values() if isinstance(p, Text)]
    answers = home.prompter
    answers.terminal = True
    answers.every("confirm", True)
    answers.every("text", lambda asked: "in my own words" if any(asked.message.startswith(q) for q in free) else "")
    managed_by(answers, lambda asked: asked.values[0])
    return answers


def managed_by(answers: Scripted, manager) -> None:
    """Answer "which session manages this machine?" with `manager`, and every other list with its first row."""
    answers.every("select", lambda asked: manager if asked.message.startswith(MANAGER) else asked.values[0])


def described(home: Home, extra: str = "") -> None:
    """This machine as trust.yaml describes it (conftest's as_the_user), with `extra` added under it."""
    home.trust((home.config / "trust.yaml").read_text() + extra)


def test_setup_needs_a_terminal(home: Home, as_the_user):
    r = run(app, ["setup"])
    assert r.exit_code == 1 and "asks its questions at a terminal" in r.output


def test_setup_is_the_users(home: Home, as_the_user, terminal):
    home.caller = Caller("unscoped", A, "x")
    r = run(app, ["setup"])
    assert r.exit_code == 1 and "setup is the user's" in r.output


def test_setup_walks_every_step_and_installs_into_the_fixture(home: Home, as_the_user, terminal, no_real_login_unit):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    managed_by(terminal, A)
    r = run(app, ["setup"])
    assert r.exit_code == 0, r.output
    t = config.load(HERE, home.home, home.config)
    assert t.scope(A) == "device" and t.autostart(HERE) == [A]
    assert not guard.missing(Context.current().fs, home.config)
    assert home.paths.unit.is_file() and ["systemctl", "--user", "enable", unit.UNIT] in no_real_login_unit.ran
    assert completion.installed("zsh", home.home) and (home.home / ".zshrc").is_file()
    assert all(v is not None for v in prefs.load(home.config).values())
    assert "setup has done what it can" in r.output
    # Run again, everything is done and nothing is asked but whether to go on.
    terminal.asked.clear()
    r = run(app, ["setup"])
    assert r.exit_code == 0 and "to do" not in r.output and terminal.asked == []


def test_setup_dry_run_changes_nothing(home: Home, as_the_user, terminal, no_real_login_unit):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    described(home, f"    autostart:\n      - {A}\n")
    before = (home.config / "trust.yaml").read_text()
    settings = home.settings.read_text()
    managed_by(terminal, select.DeviceManagers.LATER)
    r = run(app, ["setup", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert r.output.count("dry run; nothing changed") >= 3
    assert (home.config / "trust.yaml").read_text() == before and home.settings.read_text() == settings
    assert not home.paths.unit.exists() and no_real_login_unit.ran == []
    assert not (home.home / ".zshrc").exists() and not prefs.path(home.config).exists()


def test_setup_goes_on_past_a_declined_step(home: Home, as_the_user, terminal):
    terminal.every("confirm", False)  # every "Go ahead?" answered no
    managed_by(terminal, select.DeviceManagers.LATER)
    r = run(app, ["setup"])
    assert r.exit_code == 0 and "setup has done what it can" in r.output
    assert guard.missing(Context.current().fs, home.config)


def test_setup_reports_a_machine_trust_describes_differently(home: Home, as_the_user, terminal):
    home.trust(f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: not-this-one\n")
    managed_by(terminal, select.DeviceManagers.LATER)
    r = run(app, ["setup"])
    assert "fix it with `claudestra machine remove` and `machine add`" in r.output


def test_setup_spawning_a_manager_needs_claude(home: Home, as_the_user, terminal):
    home.claude = None
    managed_by(terminal, select.DeviceManagers.NEW)
    r = run(app, ["setup", "--dry-run"])
    assert "claude is not on PATH, so no session can be spawned" in r.output


def test_setup_describes_a_fresh_machine_and_grants_its_manager(home: Home, as_the_user, terminal, no_real_login_unit):
    """With no trust.yaml, the first step describes this machine, and the later steps, which need it
    described, then run: the device-scope grant, autostart and the login unit."""
    (home.config / "trust.yaml").unlink()
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    typed = terminal.by_kind["text"]
    terminal.every("text", lambda asked: "u@here" if "ssh" in asked.message else typed(asked))
    managed_by(terminal, A)
    r = run(app, ["setup"])
    assert r.exit_code == 0, r.output
    # The migration of the staff file this test wrote by hand needs the machine described first, so it is not
    # offered, and a line says why; every step of setup itself ran.
    assert "refused" not in r.output
    assert "claudestra's config is not migrated yet: this machine does not match trust.yaml" in r.output
    t = config.load(HERE, home.home, home.config)
    assert t.machines[HERE.lower()].ssh == "u@here"
    assert t.scope(A) == "device" and t.autostart(HERE) == [A]
    assert home.paths.unit.is_file() and ["systemctl", "--user", "enable", unit.UNIT] in no_real_login_unit.ran


# --- preferences ----------------------------------------------------------------------------------------


def test_preferences_show_set_and_refuse(home: Home, as_the_user):
    key = next(iter(PREFERENCES))
    value = next(iter(PREFERENCES[key].choices))
    r = run(app, ["preferences", "list"])
    assert r.exit_code == 0 and f"{key}: -" in r.output and "not chosen" in r.output
    r = run(app, ["preferences", "set", key, value, "-y"])
    assert r.exit_code == 0, r.output
    assert prefs.load(home.config)[key] == value
    r = run(app, ["preferences", "list", "--json"])
    assert r.exit_code == 0 and f'"value": "{value}"' in r.output
    r = run(app, ["preferences", "set", "no-such", value])
    assert r.exit_code == 1 and "a preference is one of" in r.output
    r = run(app, ["preferences", "set", key, "no-such-value", "-y"])
    assert r.exit_code == 1 and "not 'no-such-value'" in r.output


def test_preferences_are_set_by_the_user_alone(home: Home):
    from claudestra.actions.preferences_list import ShowPreferences
    from claudestra.actions.preferences_set import SetPreference
    from claudestra.errors import Refused

    key = next(iter(PREFERENCES))
    value = next(iter(PREFERENCES[key].choices))
    home.acting(Caller("unscoped", A, "x", 1))
    with pytest.raises(Refused):
        SetPreference(key, value).perform()
    assert prefs.load(home.config)[key] is None
    assert ShowPreferences().perform()[key] is None  # anyone may read them


def test_a_broken_preferences_file_is_reported_and_written_afresh(home: Home, as_the_user):
    key = next(iter(PREFERENCES))
    value = next(iter(PREFERENCES[key].choices))
    broken = prefs.path(home.config)
    broken.write_text("{not: [closed")
    r = run(app, ["config", "check"])
    assert "cannot be read" in r.output
    r = run(app, ["preferences", "set", key, value, "-y"])
    assert r.exit_code == 0, r.output
    assert prefs.load(home.config)[key] == value
    assert broken.with_name(broken.name + ".unreadable").read_text() == "{not: [closed"
    broken.write_text(f"{key}: nonsense\nextra: 1\n")
    found = prefs.problems(home.config)
    assert f"{broken.name}: extra: is not a preference" in found
    assert any("'nonsense'" in p and "reads as not chosen" in p for p in found)
    assert prefs.load(home.config)[key] is None
