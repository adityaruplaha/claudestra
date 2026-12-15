"""The staff and lifecycle commands' own logic (cli/staff.py): which claude runs, autostart's arguments, the
staff list in its three forms, and hire, describe, dismiss and spawn from the command line; and the summary's
reading of who sent what (ops/summary.py)."""

from __future__ import annotations

import json

import pytest
import typer

from claudestra.actions.autostart import Autostart
from claudestra.caller import Caller
from claudestra.cli import app, session, ui
from claudestra.errors import Refused
from claudestra.ops import summary
from claudestra.vocabulary import Kind

from conftest import HERE, HUMAN, A, B, C, D, Home, Scripted, aged, argv, run


def test_which_claude_runs(home: Home):
    """--claude from the user or the login unit, which the context then starts sessions with; else PATH's, which
    the context found when it was made."""
    home.transcript(B, home.folder("w"))
    home.claude = "/path/claude"
    for caller, given in ((HUMAN, "/x/claude"), (Caller("login"), "/y/claude")):
        c = home.acting(caller)
        assert ui.claude_to_run(given) == c.claude == given
        assert ui.claude_to_run(None) == given
    c = home.acting(Caller(Kind.UNSCOPED, B, "x", 1))
    with pytest.raises(Refused, match="--claude is for the user"):  # not a session's to give
        ui.claude_to_run("/z/claude")
    assert ui.claude_to_run(None) == c.claude == "/path/claude"
    home.claude = None  # PATH has none
    home.context()
    with pytest.raises(typer.Exit):
        ui.claude_to_run(None)


def test_autostart_with_nothing_to_start_or_with_names(home: Home, as_the_user):
    r = run(app, ["autostart", "--claude", "/bin/false", "--dry-run"])
    assert r.exit_code == 1 and "autostarts nothing" in r.output
    with pytest.raises(typer.Exit):
        session._sessions(None, ["one"], True)


def test_autostart_dry_run_plans_each_autostart_staffer(home: Home, as_the_user):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.trust((home.config / "trust.yaml").read_text() + f"    autostart:\n      - {A}\n")
    r = run(app, ["autostart", "--claude", "/bin/false", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "one" in r.output and "dry run; nothing changed" in r.output


@pytest.fixture
def staffed(home: Home, as_the_user):
    """A device scope over the home, a folder manager over ~/w, a specialist under it, and one elsewhere."""
    for sid, rel in ((A, "w"), (B, "w/sub"), (C, ""), (D, "x")):
        home.transcript(sid, home.folder(rel) if rel else home.home)
    home.staff_file(C, "device", {HERE: str(home.home)})
    home.staff_file(A, "manager", {HERE: "~/w"})
    home.staff_file(B, "worker", {HERE: "~/w/sub"})
    home.staff_file(D, "far", {"elsewhere": "~/x"})
    home.trust(
        (home.config / "trust.yaml").read_text() + f"sessions:\n  {A}:\n    scope: folder\n  {C}:\n    scope: device\n"
    )


def test_autostart_is_a_device_scopes_only_where_the_user_allows_it(home: Home, staffed, server):
    """`autostart` is the user's and the login unit's. Allowed a device scope, it starts each autostart staffer
    `session start (autostart)` lets it start, reports each other one refused, and leaves itself out, since it is
    running; a manager or a specialist is refused whatever the device scope is allowed."""
    tmp, _ = server
    trust = (home.config / "trust.yaml").read_text()
    home.trust(trust.replace("    home:", f"    autostart: [{A}, {B}, {C}]\n    home:", 1))
    device = Caller(Kind.DEVICE, C, "device", 1)
    for caller in (HUMAN, Caller(Kind.LOGIN)):
        home.acting(caller)
        assert Autostart().perform() == [A, B, C]
    home.acting(device)
    r = run(app, ["autostart", "-y"])
    assert r.exit_code == 1 and "refused: autostart is for the user at a terminal or login" in r.output

    home.acting(HUMAN)
    assert run(app, ["permissions", "allow", "autostart", "device", "-y"]).exit_code == 0
    for caller in (home.manager(A, "manager", home.home / "w"), Caller(Kind.UNSCOPED, B, "worker", 1)):
        home.acting(caller)
        r = run(app, ["autostart", "-y"])
        assert r.exit_code == 1 and "refused: autostart is for a device-scope session" in r.output
    home.acting(device)
    r = run(app, ["autostart", "-y", "--json"])
    assert r.exit_code == 1  # one of them refused
    changes = {ch["target"]: ch for ch in json.loads(r.stdout)["changes"]}
    assert set(changes) == {"manager", "worker"}  # not the device scope itself
    assert changes["manager"]["done"] and A in argv(tmp)
    assert "relation to it is device over a managed specialist" in changes["worker"]["refused"]

    home.acting(HUMAN)
    for name in ("manager", "worker"):
        assert run(app, ["staff", "autostart", name, "off", "-y"]).exit_code == 0
    home.acting(device)
    r = run(app, ["autostart", "-y"])
    assert r.exit_code == 1 and f"autostarts nothing on {HERE} but the session calling" in r.output


def test_staff_list_as_a_table_a_tree_and_json(home: Home, staffed):
    r = run(app, ["staff", "list"])
    assert r.exit_code == 0, r.output
    assert "lives on" in r.output and "folder" in r.output and "device" in r.output
    r = run(app, ["staff", "list", "--tree"])
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    at = {name: next(i for i, ln in enumerate(lines) if f"{name} " in ln) for name in ("device", "manager", "worker")}
    assert lines[0].startswith("the user") and at["device"] < at["manager"] < at["worker"]
    indent = {n: len(lines[i]) - len(lines[i].lstrip("│├└─ ")) for n, i in at.items()}
    assert indent["device"] < indent["manager"] < indent["worker"]
    assert "far" not in r.output  # not on this machine
    r = run(app, ["staff", "list", "--json"])
    rows = {row["name"]: row for row in json.loads(r.output)}
    assert rows["worker"]["answers_to"] == A and rows["manager"]["answers_to"] == C
    assert rows["device"]["answers_to"] is None and rows["far"]["folder"] is None
    assert rows["far"]["answers_to"] == C  # its transcript is here, so it lives here, whatever folders it names


def test_a_manager_with_a_folder_here_answers_to_the_device_scope_of_the_machine_it_lives_on(home: Home, as_the_user):
    """A folder here makes a staffer a visitor, not one of this machine's: staff list names its own machine's
    device scope as its boss, and the tree says where it lives."""
    home.transcript(C, home.home)
    home.staff_file(C, "here-dev", {HERE: "~/"})
    home.staff_file(D, "far-dev", {"FAR": "~/"})
    home.staff_file(A, "far-mgr", {"FAR": "~/w", HERE: "~/w"})
    home.folder("w")
    home.trust(
        (home.config / "trust.yaml").read_text()
        + "  FAR:\n    home: /far\n    machine_id: far-id\n"
        + f"sessions:\n  {A}:\n    scope: folder\n  {C}:\n    scope: device\n  {D}:\n    scope: device\n"
    )
    rows = {row["name"]: row for row in json.loads(run(app, ["staff", "list", "--json"]).output)}
    assert rows["far-mgr"]["answers_to"] == D
    r = run(app, ["staff", "list", "--tree"])
    assert r.exit_code == 0, r.output
    line = next(ln for ln in r.output.splitlines() if "far-mgr" in ln)
    assert "lives on FAR, answers to far-dev" in line
    assert len(line) - len(line.lstrip("│├└─ ")) == len("├── ")  # at the root, not under here-dev


def test_hire_asks_for_the_description_at_a_terminal(home: Home, as_the_user, at_terminal: Scripted):
    aged(home.transcript(A, home.folder("w")))
    at_terminal.answer("Works on w.", True)
    r = run(app, ["staff", "hire", A, "--name", "one"])
    assert r.exit_code == 0, r.output
    assert "description: Works on w." in (home.config / "staff.d" / f"{A}.yaml").read_text()


def test_hire_refused_for_another_reason_says_so(home: Home, as_the_user):
    aged(home.transcript(A, home.folder("w")))
    home.staff_file(B, "taken", {HERE: "~/w"})
    r = run(app, ["staff", "hire", A, "--name", "taken", "--description", "x", "-y"])
    assert r.exit_code == 1 and "already named 'taken'" in r.output


def test_describe_and_dismiss_from_the_command_line(home: Home, as_the_user):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    r = run(app, ["staff", "describe", "one", "Works on w now.", "-y"])
    assert r.exit_code == 0 and "described" in r.output
    assert "Works on w now." in (home.config / "staff.d" / f"{A}.yaml").read_text()
    r = run(app, ["staff", "dismiss", "one", "--dry-run"])
    assert r.exit_code == 0 and (home.config / "staff.d" / f"{A}.yaml").exists()


def test_spawn_dry_run_plans_and_starts_nothing(home: Home, as_the_user, tmp_path):
    w = home.folder("w")
    args = ["session", "spawn", str(w), "--claude", "/bin/false", "--dry-run"]
    r = run(app, [*args, "--staff", "--name", "new", "--prompt", "brief", "--description", "d"])
    assert r.exit_code == 0, r.output
    assert "dry run" in r.output and not any((home.config / "staff.d").iterdir())


# --- summary --------------------------------------------------------------------------------------------


def test_summary_counts_what_arrived_from_elsewhere(home: Home):
    from claudestra.claude_fs import ClaudeFS

    w = home.folder("w")
    user = lambda **kw: {"type": "user", "sessionId": A, **kw}  # noqa: E731
    t = home.transcript(
        A,
        w,
        [
            user(origin={"kind": "human"}, message={"content": "do it"}),
            user(isCompactSummary=True, message={"content": "summary"}),
            user(isMeta=True, message={"content": "meta"}),
            user(message={"content": [{"type": "tool_result", "content": "ok"}]}),
            user(origin={"kind": "peer"}, message={"content": "from a peer"}),
            user(message={}),
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "first"}]}},
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "  done.  "}, {"type": "text", "text": " "}]},
            },
            {"type": "assistant", "message": {"content": "not a list"}},
        ],
    )
    s = summary.summarise(ClaudeFS(home.home), t)
    assert s.typed == ["do it"] and s.last_reply == "done."
    assert s.relayed["summary"] == 1 and s.relayed["meta"] == 1 and sum(s.relayed.values()) >= 3
    assert "tool_result" not in s.relayed


# --- staffers that live on another machine ------------------------------------------------------------


def test_staff_list_filters_and_local_folders(home: Home, as_the_user):
    """staff list shows the staff on every machine, filtered by scope and residency; list-missing those that live
    elsewhere with no folder here; local-folder assign and remove give one a folder here and take it away."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "resident", {HERE: "~/w"})
    home.staff_file(B, "far-only", {"FAR": "~/x"})
    home.staff_file(C, "visitor", {"FAR": "~/x", HERE: "~/w"})
    home.trust(
        (home.config / "trust.yaml").read_text() + f"sessions:\n  {B}:\n    scope: folder\n  {A}:\n    scope: device\n"
    )

    def names(*args: str) -> list[str]:
        r = run(app, ["staff", "list", *args, "--json"])
        assert r.exit_code == 0, r.output
        return sorted(x["name"] for x in json.loads(r.output))

    assert names() == ["far-only", "resident", "visitor"]
    assert names("--resident") == ["resident"]
    assert names("--non-resident") == ["far-only", "visitor"]
    assert names("--visitors") == ["visitor"]
    assert names("--resident", "--visitors") == ["resident", "visitor"]
    assert names("--scope", "folder") == ["far-only"]
    assert names("--scope", "device,folder") == ["far-only", "resident"]
    assert names("--scope", "folder", "--resident") == []
    assert run(app, ["staff", "list", "--scope", "manager"]).exit_code != 0
    r = run(app, ["staff", "list"])
    assert r.output.count("FAR") == 2 and HERE in r.output
    far = next(line for line in r.output.splitlines() if line.startswith("far-only"))
    assert "~/x" not in far  # only a folder on this machine is shown, never one on the machine it lives on
    r = run(app, ["staff", "local-folder", "list-missing", "--json"])
    assert [x["name"] for x in json.loads(r.output)] == ["far-only"]
    home.staff_file(D, "far-device", {"FAR": "~/"})  # a device scope never has a folder on another machine
    home.trust((home.config / "trust.yaml").read_text() + f"  {D}:\n    scope: device\n")
    r = run(app, ["staff", "local-folder", "list-missing", "--json"])
    assert [x["name"] for x in json.loads(r.output)] == ["far-only"]
    r = run(app, ["staff", "local-folder", "assign", "far-device", str(home.folder("v")), "-y"])
    assert r.exit_code == 1 and "is a device scope" in r.output and "device-scopes-machine-bound no" in r.output
    assert run(app, ["preferences", "set", "device-scopes-machine-bound", "no", "-y"]).exit_code == 0
    r = run(app, ["staff", "local-folder", "list-missing", "--json"])
    assert [x["name"] for x in json.loads(r.output)] == ["far-device", "far-only"]  # no longer bound: listed
    r = run(app, ["staff", "local-folder", "assign", "far-device", str(home.folder("v")), "-y"])
    assert r.exit_code == 0 and "warning: 'far-device' is a device scope" in r.output
    r = run(app, ["staff", "local-folder", "assign", "far-only", str(home.folder("v")), "-y"])
    assert r.exit_code == 0 and "assigned" in r.output
    assert names("--visitors") == ["far-device", "far-only", "visitor"]
    r = run(app, ["staff", "local-folder", "list-missing"])
    assert "has a folder here" in r.output
    r = run(app, ["staff", "local-folder", "remove", "far-only", "-y"])
    assert r.exit_code == 0 and "removed" in r.output


def test_staff_autostart_turns_it_on_and_off_and_says_when_there_is_nothing_to_change(home: Home, as_the_user):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.trust(f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable_id()}\n    autostart: [{A}]\n")
    r = run(app, ["staff", "autostart", "one", "on", "-y"])
    assert r.exit_code == 0 and "nothing to change" in r.output and "already starts at login" in r.output
    assert run(app, ["staff", "autostart", "one", "off", "-y"]).exit_code == 0
    assert A not in (home.config / "trust.yaml").read_text().split("autostart")[-1]
    r = run(app, ["staff", "autostart", "one", "off", "-y", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["changes"][0]["unchanged"].endswith(
        "does not start at login on " + HERE
    )


def test_staff_autostart_at_a_terminal_ticks_the_staffers_that_start_at_login(
    home: Home, as_the_user, at_terminal: Scripted
):
    """With no staffer named, the machine's staffers are listed with those that start at login ticked; what is
    ticked is what starts, each change its own."""
    from claudestra.config import STAFF
    from claudestra.schema import StaffEntry

    for sid, name in [(A, "one"), (B, "two"), (C, "three")]:
        home.transcript(sid, home.folder("w"))
        f = home.staff_file(sid, name, {HERE: "~/w"})
        entry = StaffEntry(name=name, folders={HERE: "~/w"}, description="test staffer")
        f.write_text(STAFF.text(entry))  # in claudestra's layout
    home.trust(
        f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable_id()}\n    autostart: [{A}, {B}]\n"
    )
    at_terminal.answer([A, C])
    r = run(app, ["staff", "autostart", "-y"])
    assert r.exit_code == 0, r.output
    [asked] = at_terminal.asked
    assert asked.checked == {A, B} and set(asked.values) == {A, B, C}
    starts = (home.config / "trust.yaml").read_text().split("autostart")[-1]
    assert A in starts and C in starts and B not in starts


def portable_id() -> str:
    from claudestra import portable

    return portable.machine_id()


def test_tags_are_ticked_set_added_and_removed(home: Home, as_the_user, at_terminal: Scripted):
    """At a terminal the current tags start ticked and what is ticked is what the target gets; --set, --add and
    --remove change them without asking which, --add and --remove for several targets each on its own."""
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w"))
    home.trust(
        f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable_id()}\n"
        "    protected:\n      - folder: ~/lab\n        tags: [machine-bound]\n"
        f"sessions:\n  {A}:\n    tags: [no-trash, no-purge]\n"
    )
    at_terminal.answer(["no-trash", "folder-bound"])
    assert run(app, ["tags", A, "-y"]).exit_code == 0
    assert at_terminal.asked[0].checked == {"no-trash", "no-purge"}

    def tags_of(sid):
        return next(e["tags"] for e in json.loads(run(app, ["tags", "--json"]).output) if e.get("session") == sid)

    assert tags_of(A) == ["folder-bound", "no-trash"]
    assert run(app, ["tags", A, "--set", "no-purge", "-y"]).exit_code == 0
    assert tags_of(A) == ["no-purge"]
    r = run(app, ["tags", A, B, "--add", "machine-bound", "-y"])
    assert r.exit_code == 0 and tags_of(A) == ["machine-bound", "no-purge"] and tags_of(B) == ["machine-bound"]
    r = run(app, ["tags", A, B, "--remove", "no-purge", "-y"])  # B has none: nothing to change there
    assert r.exit_code == 0 and "not tagged no-purge already" in r.output and tags_of(A) == ["machine-bound"]
    r = run(app, ["tags", "--json"])
    assert {"kind": "folder", "folder": "~/lab", "machine": HERE, "tags": ["machine-bound"]} in json.loads(r.output)


def test_scope_and_autostart_with_no_value_off_a_terminal_show_what_it_has(home: Home, as_the_user):
    """At a terminal the picker starts on the current value; off one, leaving the value out reads it."""
    import json

    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.trust(
        f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable_id()}\n    autostart: [{A}]\n"
        f"sessions:\n  {A}:\n    scope: folder\n"
    )
    r = run(app, ["staff", "scope", "one"])
    assert r.exit_code == 0 and "one: folder" in r.output
    r = run(app, ["--json", "staff", "autostart", "one"])
    assert r.exit_code == 0 and json.loads(r.output)["autostart"] == "on"
