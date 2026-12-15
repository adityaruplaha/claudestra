"""The CLI: pickers, confirmation and the bare-`claudestra` menu, answered as each test says (there is no terminal
under pytest), the preamble every changing command runs, and the output."""

from __future__ import annotations

import json

from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.context import Context
from claudestra.vocabulary import Kind

from conftest import HERE, A, B, Home, Scripted, aged, run


def test_no_terminal_never_prompts(home: Home):
    home.transcript(A, home.folder("w"))
    r = run(app, ["session", "show"])
    assert r.exit_code == 1 and "only at a terminal" in r.output
    assert home.prompter.asked == []


def test_picker_fills_a_missing_session(home: Home, at_terminal: Scripted):
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w"))
    at_terminal.answer(B)
    r = run(app, ["session", "show", "--json"])
    assert r.exit_code == 0, r.output
    [asked] = at_terminal.asked
    assert set(asked.values) == {A, B} and f'"session": "{B}"' in r.output


def test_menu_lists_commands_and_runs_the_chosen_one(home: Home, at_terminal: Scripted):
    home.transcript(A, home.folder("w"))
    at_terminal.answer("audit")
    r = run(app, [])
    assert "two-homes" in r.output and {
        "session list",
        "staff list",
        "session move",
        "trash add",
        "session send",
        "trash purge",
        "setup",
    } <= set(at_terminal.asked[0].values)
    at_terminal.answer("trash list")
    assert run(app, []).exit_code == 0  # a group's command, reached through the menu


def test_menu_asks_for_what_a_command_requires_before_running_it(home: Home, at_terminal: Scripted):
    home.transcript(A, home.folder("w"))
    at_terminal.answer("open-items search", "nothing like this", "all")  # then its own picker, whose items
    r = run(app, [])
    assert r.exit_code == 0, r.output
    assert at_terminal.asked[1].message == "Text:"


def test_a_cancelled_question_ends_the_command_saying_so_and_under_json_as_json(home: Home, at_terminal: Scripted):
    home.transcript(A, home.folder("w"))
    at_terminal.answer(None, None)
    r = run(app, ["session", "show"])
    assert r.exit_code == 130 and r.stderr == "cancelled; nothing changed\n" and r.stdout == ""
    r = run(app, ["session", "show", "--json"])
    assert r.exit_code == 130 and json.loads(r.stderr) == {"error": "cancelled; nothing changed"} and r.stdout == ""


def test_confirmation(home: Home, as_the_user, at_terminal: Scripted):
    tr = aged(home.transcript(A, home.folder("w")))
    for answer in (False, None):  # a no, and a question left unanswered, which is one
        at_terminal.answer(answer)
        r = run(app, ["session", "rename", A, "new"])
        assert r.exit_code == 1 and "nothing changed" in r.output and "new" not in tr.read_text()
    r = run(app, ["session", "rename", A, "new", "--dry-run"])
    assert "dry run" in r.output and "new" not in tr.read_text()
    r = run(app, ["session", "rename", A, "new", "-y"])  # not asked: no answer is waiting
    assert r.exit_code == 0, r.output
    assert '"customTitle":"new"' in tr.read_text()
    assert [q.kind for q in at_terminal.asked] == ["confirm", "confirm"]


def test_preamble_refuses_another_home_or_config_for_a_claude_session(home: Home, as_the_user, monkeypatch):
    aged(home.transcript(A, home.folder("w")))
    home.caller, home.overridden = Caller(Kind.UNSCOPED, B, "x"), True
    r = run(app, ["session", "rename", A, "new", "-y"])
    assert r.exit_code == 1 and "honoured for the user only" in r.output
    # What counts as pointing claudestra elsewhere: either option, or the config override in the environment,
    # so a staffer cannot hand itself a scope.
    monkeypatch.setenv("HOME", str(home.home))
    assert not Context.production().overridden
    assert Context.production(home=home.home).overridden and Context.production(config=home.config).overridden
    monkeypatch.setenv("CLAUDESTRA_CONFIG", str(home.config))
    assert Context.production().overridden


def test_preamble_refuses_a_machine_not_in_trust(home: Home):
    aged(home.transcript(A, home.folder("w")))
    r = run(app, ["session", "rename", A, "new", "-y"])
    assert r.exit_code == 1 and "does not match trust.yaml" in r.output


def test_names_print_as_written_and_lines_do_not_wrap(home: Home):
    home.transcript(A, home.folder("a-very-long-folder-name/that-goes/on-and-on/and-on-and-on"))
    home.staff_file(A, "[my-stack] manager", {"anyhost": "~/w"})
    r = run(app, ["session", "list"])
    assert "[my-stack] manager" in r.output
    assert any("a-very-long-folder-name/that-goes/on-and-on/and-on-and-on" in line for line in r.output.splitlines())


def test_the_global_options_go_before_or_after_the_command(home: Home):
    """--json given to claudestra or to the command is the same; a command with no JSON form refuses it."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    for group in ("session", "staff"):
        a = run(app, ["--json", group, "list"]).output
        assert a == run(app, [group, "list", "--json"]).output and A in a
    for args in (["--json", "session", "attach"], ["session", "attach", "--json"]):
        r = run(app, args)
        assert r.exit_code != 0 and "has no JSON form" in r.output


def test_a_usage_error_under_json_is_json(home: Home, as_the_user):
    """An option, argument or value the command line rejects is refused as JSON under --json, wherever --json is,
    and as typer's panel without it."""
    import json

    for args in (
        ["--json", "open-items", "list", "--no-such-option"],
        ["open-items", "list", "--no-such-option", "--json"],
        ["--json", "session", "peek", A, "--lines", "many"],
        ["--json", "no-such-command"],
    ):
        r = run(app, args)
        assert r.exit_code == 2 and json.loads(r.stderr)["error"].startswith("usage: "), args
    r = run(app, ["open-items", "list", "--no-such-option"])
    assert r.exit_code == 2 and "No such option" in r.stderr and not r.stderr.startswith("{")


def test_a_change_with_json_gives_its_record_and_nothing_else(home: Home, as_the_user, at_terminal):
    """Every change, with --json, ends with one record on standard output, one entry for each thing it acted on:
    its plan, whether it ran, and why it was refused. At a terminal it needs --yes, since its plan is not shown."""
    import json

    tr = aged(home.transcript(A, home.folder("w")))
    aged(home.transcript(B, home.folder("w")))
    home.staff_file(B, "two", {HERE: "~/w"})  # a staffer, so not to be trashed

    r = run(app, ["--json", "session", "rename", A, "new"])
    assert r.exit_code == 1 and "needs --yes" in r.output and "new" not in tr.read_text()

    r = run(app, ["session", "rename", A, "new", "--json", "--dry-run"])
    got = json.loads(r.stdout)
    assert r.exit_code == 0 and got["dry_run"] and not got["changes"][0]["done"]
    assert "'new'" in got["changes"][0]["plan"][0] and "new" not in tr.read_text()

    r = run(app, ["--json", "-y", "session", "rename", A, "new"])
    [change] = json.loads(r.stdout)["changes"]
    assert r.exit_code == 0 and change["done"] and change["refused"] is None

    r = run(app, ["trash", "add", A, B, "--recent-minutes", "0", "--json", "-y"])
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
    # A command's own options are offered; the global ones it also takes are not, since they are listed once.
    env["_TYPER_COMPLETE_ARGS"] = "claudestra session spawn --"
    r = subprocess.run(run_it, env=env, capture_output=True, text=True, timeout=60)
    assert '"--prompt"' in r.stdout and '"--model"' in r.stdout and "--json" not in r.stdout
