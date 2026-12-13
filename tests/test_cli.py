"""The CLI: pickers, confirmation and the bare-`claudestra` menu with questionary answered by stand-ins
(there is no terminal under pytest), the preamble every changing command runs, and the output."""

from __future__ import annotations

import pytest

from claudestra import context as context_mod
from claudestra.caller import Caller
from claudestra.cli import app, ui
from claudestra.cli import base as app_mod

from conftest import HERE, A, Answer, B, Home, aged, run


def test_no_terminal_never_prompts(home: Home, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(ui.questionary, "select", lambda *a, **k: pytest.fail("prompted without a terminal"))
    home.transcript(A, home.folder("w"))
    r = run(app, [*home.cli_args(), "session", "show"])
    assert r.exit_code == 1 and "only at a terminal" in r.output


def test_picker_fills_a_missing_session(home: Home, at_terminal, monkeypatch: pytest.MonkeyPatch):
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w"))
    seen = {}

    def select(message, choices, **kw):
        seen["values"] = [c.value for c in choices]
        return Answer(B)

    monkeypatch.setattr(ui.questionary, "select", select)
    r = run(app, [*home.cli_args(), "session", "show", "--json"])
    assert r.exit_code == 0, r.output
    assert set(seen["values"]) == {A, B} and f'"session": "{B}"' in r.output


def test_menu_lists_commands_and_runs_the_chosen_one(home: Home, at_terminal, monkeypatch: pytest.MonkeyPatch):
    home.transcript(A, home.folder("w"))
    offered = {}

    def select(message, choices, **kw):
        offered["names"] = [c.value for c in choices]
        return Answer("audit")

    monkeypatch.setattr(app_mod.questionary, "select", select)
    r = run(app, home.cli_args())
    assert "two-homes" in r.output and {
        "session list",
        "staff list",
        "session move",
        "trash add",
        "session send",
        "trash purge",
        "setup",
    } <= set(offered["names"])
    monkeypatch.setattr(app_mod.questionary, "select", lambda *a, **k: Answer("trash list"))
    assert run(app, home.cli_args()).exit_code == 0  # a group's command, reached through the menu


def test_cancelled_picker_changes_nothing(home: Home, at_terminal, monkeypatch: pytest.MonkeyPatch):
    home.transcript(A, home.folder("w"))
    monkeypatch.setattr(ui.questionary, "select", lambda *a, **k: Answer(None))
    assert run(app, [*home.cli_args(), "session", "show"]).exit_code == 130


def test_confirmation(home: Home, as_him, at_terminal, monkeypatch: pytest.MonkeyPatch):
    tr = aged(home.transcript(A, home.folder("w")))
    monkeypatch.setattr(ui.questionary, "confirm", lambda *a, **k: Answer(False))
    r = run(app, [*home.cli_args(), "session", "rename", A, "new"])
    assert "nothing changed" in r.output and "new" not in tr.read_text()
    r = run(app, [*home.cli_args(), "session", "rename", A, "new", "--dry-run"])
    assert "dry run" in r.output and "new" not in tr.read_text()
    monkeypatch.setattr(ui.questionary, "confirm", lambda *a, **k: pytest.fail("asked despite -y"))
    r = run(app, [*home.cli_args(), "session", "rename", A, "new", "-y"])
    assert r.exit_code == 0, r.output
    assert '"customTitle":"new"' in tr.read_text()


def test_preamble_refuses_test_options_for_a_claude_session(home: Home, as_him, monkeypatch: pytest.MonkeyPatch):
    aged(home.transcript(A, home.folder("w")))
    monkeypatch.setattr(context_mod, "identify", lambda *a, **k: Caller("unscoped", B, "x", 1))
    r = run(app, [*home.cli_args(), "session", "rename", A, "new", "-y"])
    assert r.exit_code == 1 and "honoured for the user only" in r.output
    # The config override in the environment is refused the same way, so a staffer cannot hand itself a scope.
    monkeypatch.setenv("CLAUDESTRA_CONFIG", str(home.config))
    r = run(app, ["session", "rename", A, "new", "-y"])  # no test option given: the variable alone is refused
    assert r.exit_code == 1 and "honoured for the user only" in r.output


def test_preamble_refuses_a_machine_not_in_trust(home: Home):
    aged(home.transcript(A, home.folder("w")))
    r = run(app, [*home.cli_args(), "session", "rename", A, "new", "-y"])
    assert r.exit_code == 1 and "does not match trust.yaml" in r.output


def test_names_print_as_written_and_lines_do_not_wrap(home: Home):
    home.transcript(A, home.folder("a-very-long-folder-name/that-goes/on-and-on/and-on-and-on"))
    home.staff_file(A, "[my-stack] manager", {"anyhost": "~/w"})
    r = run(app, [*home.cli_args(), "session", "list"])
    assert "[my-stack] manager" in r.output
    assert any("a-very-long-folder-name/that-goes/on-and-on/and-on-and-on" in line for line in r.output.splitlines())


def test_the_global_options_go_before_or_after_the_command(home: Home):
    """--json given to claudestra or to the command is the same; a command with no JSON form refuses it."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    for group in ("session", "staff"):
        a = run(app, [*home.cli_args(), "--json", group, "list"]).output
        assert a == run(app, [*home.cli_args(), group, "list", "--json"]).output and A in a
    for args in (["--json", "session", "attach"], ["session", "attach", "--json"]):
        r = run(app, [*home.cli_args(), *args])
        assert r.exit_code != 0 and "has no JSON form" in r.output


def test_a_usage_error_under_json_is_json(home: Home, as_him):
    """An option, argument or value the command line rejects is refused as JSON under --json, wherever --json is,
    and as typer's panel without it."""
    import json

    for args in (
        ["--json", "open-items", "list", "--no-such-option"],
        ["open-items", "list", "--no-such-option", "--json"],
        ["--json", "session", "peek", A, "--lines", "many"],
        ["--json", "no-such-command"],
    ):
        r = run(app, [*home.cli_args(), *args])
        assert r.exit_code == 2 and json.loads(r.stderr)["error"].startswith("usage: "), args
    r = run(app, [*home.cli_args(), "open-items", "list", "--no-such-option"])
    assert r.exit_code == 2 and "No such option" in r.stderr and not r.stderr.startswith("{")


def test_a_change_with_json_gives_its_record_and_nothing_else(home: Home, as_him, at_terminal):
    """Every change, with --json, ends with one record on standard output, one entry for each thing it acted on:
    its plan, whether it ran, and why it was refused. At a terminal it needs --yes, since its plan is not shown."""
    import json

    tr = aged(home.transcript(A, home.folder("w")))
    aged(home.transcript(B, home.folder("w")))
    home.staff_file(B, "two", {HERE: "~/w"})  # a staffer, so not to be trashed

    r = run(app, [*home.cli_args(), "--json", "session", "rename", A, "new"])
    assert r.exit_code == 1 and "needs --yes" in r.output and "new" not in tr.read_text()

    r = run(app, [*home.cli_args(), "session", "rename", A, "new", "--json", "--dry-run"])
    got = json.loads(r.stdout)
    assert r.exit_code == 0 and got["dry_run"] and not got["changes"][0]["done"]
    assert "'new'" in got["changes"][0]["plan"][0] and "new" not in tr.read_text()

    r = run(app, [*home.cli_args(), "--json", "-y", "session", "rename", A, "new"])
    [change] = json.loads(r.stdout)["changes"]
    assert r.exit_code == 0 and change["done"] and change["refused"] is None

    r = run(app, [*home.cli_args(), "trash", "add", A, B, "--recent-minutes", "0", "--json", "-y"])
    changes = {ch["target"]: ch for ch in json.loads(r.stdout)["changes"]}
    assert r.exit_code == 1 and changes["new"]["done"] and "staff" in changes["two"]["refused"]


def test_completion_prints_and_installs_nothing():
    r = run(app, ["install", "completion", "--print", "zsh"])
    assert r.exit_code == 0 and "compdef" in r.output
    assert run(app, ["--install-completion"]).exit_code != 0  # the installer is not offered


def test_a_shell_asking_for_completions_gets_them(tmp_path):
    """Typer answers a shell only once its completion protocols are loaded, which claudestra does itself."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "_CLAUDESTRA_COMPLETE": "complete_zsh", "_TYPER_COMPLETE_ARGS": "claudestra sess"}
    env["HOME"] = str(tmp_path)
    run_it = [sys.executable, "-c", "from claudestra.cli import app; app(prog_name='claudestra')"]
    r = subprocess.run(run_it, env=env, capture_output=True, text=True, timeout=60)
    assert '"session"' in r.stdout and "not supported" not in r.stdout + r.stderr
