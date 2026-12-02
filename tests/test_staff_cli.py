"""The staff and lifecycle commands' own logic (cli/staff.py): which claude runs, autostart's arguments, the
staff list in its three forms, and hire, describe, dismiss and spawn from the command line; and the summary's
reading of who sent what (ops/summary.py)."""

from __future__ import annotations

import json
import uuid

import pytest
import typer

from claudestra.cli import app, staff, ui
from claudestra.ops import summary

from conftest import HERE, A, Answer, B, C, D, Home, aged, run

SOCKET = ["--socket", f"camtest-{uuid.uuid4().hex[:8]}"]  # never the real tmux server


def test_which_claude_runs(monkeypatch: pytest.MonkeyPatch):
    assert staff._claude("human", "/x/claude", None) == "/x/claude"
    assert staff._claude("login", "/x/claude", None) == "/x/claude"
    with pytest.raises(typer.Exit):  # --claude is not a session's to give
        staff._claude("folder", "/x/claude", None)
    monkeypatch.setenv("CAM_CLAUDE", "/test/claude")
    assert staff._claude("folder", None, "camtest-1") == "/test/claude"
    with pytest.raises(typer.Exit):  # the test stand-in only on a test tmux server
        staff._claude("folder", None, None)
    monkeypatch.delenv("CAM_CLAUDE")
    monkeypatch.setattr(staff.shutil, "which", lambda name: "/usr/bin/claude")
    assert staff._claude("folder", None, None) == "/usr/bin/claude"
    monkeypatch.setattr(staff.shutil, "which", lambda name: None)
    with pytest.raises(typer.Exit):
        staff._claude("human", None, None)


def test_autostart_with_nothing_to_start_or_with_names(home: Home, as_him):
    r = run(app, [*home.cli_args(), "autostart", "--claude", "/bin/false", "--dry-run", *SOCKET])
    assert r.exit_code == 1 and "autostarts nothing" in r.output
    with pytest.raises(typer.Exit):
        staff._sessions(None, ["one"], True)


def test_autostart_dry_run_plans_each_autostart_staffer(home: Home, as_him):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.trust((home.config / "trust.yaml").read_text() + f"    autostart:\n      - {A}\n")
    r = run(app, [*home.cli_args(), "autostart", "--claude", "/bin/false", "--dry-run", *SOCKET])
    assert r.exit_code == 0, r.output
    assert "one" in r.output and "dry run; nothing changed" in r.output


@pytest.fixture
def staffed(home: Home, as_him):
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


def test_staff_list_as_a_table_a_tree_and_json(home: Home, staffed):
    r = run(app, [*home.cli_args(), "staff", "list"])
    assert r.exit_code == 0, r.output
    assert "lives on" in r.output and "folder" in r.output and "device" in r.output
    r = run(app, [*home.cli_args(), "staff", "list", "--tree"])
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    at = {name: next(i for i, ln in enumerate(lines) if f"{name} " in ln) for name in ("device", "manager", "worker")}
    assert lines[0].startswith("the user") and at["device"] < at["manager"] < at["worker"]
    indent = {n: len(lines[i]) - len(lines[i].lstrip("│├└─ ")) for n, i in at.items()}
    assert indent["device"] < indent["manager"] < indent["worker"]
    assert "far" not in r.output  # not on this machine
    r = run(app, [*home.cli_args(), "staff", "list", "--json"])
    rows = {row["name"]: row for row in json.loads(r.output)}
    assert rows["worker"]["answers_to"] == A and rows["manager"]["answers_to"] == C
    assert rows["device"]["answers_to"] is None and rows["far"]["folder"] is None and rows["far"]["answers_to"] is None


def test_hire_asks_for_the_description_at_a_terminal(home: Home, as_him, at_terminal, monkeypatch):
    aged(home.transcript(A, home.folder("w")))
    monkeypatch.setattr(ui.questionary, "text", lambda *a, **k: Answer("Works on w."))
    monkeypatch.setattr(ui.questionary, "confirm", lambda *a, **k: Answer(True))
    r = run(app, [*home.cli_args(), "staff", "hire", A, "--name", "one"])
    assert r.exit_code == 0, r.output
    assert "description: Works on w." in (home.config / "staff.d" / f"{A}.yaml").read_text()


def test_hire_refused_for_another_reason_says_so(home: Home, as_him):
    aged(home.transcript(A, home.folder("w")))
    home.staff_file(B, "taken", {HERE: "~/w"})
    r = run(app, [*home.cli_args(), "staff", "hire", A, "--name", "taken", "--description", "x", "-y"])
    assert r.exit_code == 1 and "already named 'taken'" in r.output


def test_describe_and_dismiss_from_the_command_line(home: Home, as_him):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    r = run(app, [*home.cli_args(), "staff", "describe", "one", "Works on w now.", "-y"])
    assert r.exit_code == 0 and "described" in r.output
    assert "Works on w now." in (home.config / "staff.d" / f"{A}.yaml").read_text()
    r = run(app, [*home.cli_args(), "staff", "dismiss", "one", "--dry-run", *SOCKET])
    assert r.exit_code == 0 and (home.config / "staff.d" / f"{A}.yaml").exists()


def test_spawn_dry_run_plans_and_starts_nothing(home: Home, as_him, tmp_path):
    w = home.folder("w")
    args = ["session", "spawn", str(w), "--claude", "/bin/false", "--dry-run", *SOCKET]
    r = run(app, [*home.cli_args(), *args, "--staff", "--name", "new", "--prompt", "brief", "--description", "d"])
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


def test_staff_list_filters_and_local_folders(home: Home, as_him):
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
        r = run(app, [*home.cli_args(), "staff", "list", *args, "--json"])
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
    assert run(app, [*home.cli_args(), "staff", "list", "--scope", "manager"]).exit_code != 0
    r = run(app, [*home.cli_args(), "staff", "list"])
    assert r.output.count("FAR") == 2 and HERE in r.output
    far = next(line for line in r.output.splitlines() if line.startswith("far-only"))
    assert "~/x" not in far  # only a folder on this machine is shown, never one on the machine it lives on
    r = run(app, [*home.cli_args(), "staff", "local-folder", "list-missing", "--json"])
    assert [x["name"] for x in json.loads(r.output)] == ["far-only"]
    home.staff_file(D, "far-device", {"FAR": "~/"})  # a device scope never has a folder on another machine
    home.trust((home.config / "trust.yaml").read_text() + f"  {D}:\n    scope: device\n")
    r = run(app, [*home.cli_args(), "staff", "local-folder", "list-missing", "--json"])
    assert [x["name"] for x in json.loads(r.output)] == ["far-only"]
    r = run(app, [*home.cli_args(), "staff", "local-folder", "assign", "far-device", str(home.folder("v")), "-y"])
    assert r.exit_code == 1 and "is a device scope" in r.output and "device-scopes-machine-bound no" in r.output
    assert run(app, [*home.cli_args(), "preferences", "device-scopes-machine-bound", "no"]).exit_code == 0
    r = run(app, [*home.cli_args(), "staff", "local-folder", "list-missing", "--json"])
    assert [x["name"] for x in json.loads(r.output)] == ["far-device", "far-only"]  # no longer bound: listed
    r = run(app, [*home.cli_args(), "staff", "local-folder", "assign", "far-device", str(home.folder("v")), "-y"])
    assert r.exit_code == 0 and "warning: 'far-device' is a device scope" in r.output
    r = run(app, [*home.cli_args(), "staff", "local-folder", "assign", "far-only", str(home.folder("v")), "-y"])
    assert r.exit_code == 0 and "assigned" in r.output
    assert names("--visitors") == ["far-device", "far-only", "visitor"]
    r = run(app, [*home.cli_args(), "staff", "local-folder", "list-missing"])
    assert "has a folder here" in r.output
    r = run(app, [*home.cli_args(), "staff", "local-folder", "remove", "far-only", "-y"])
    assert r.exit_code == 0 and "removed" in r.output


def test_autostart_offers_to_remove_only_those_listed(home: Home, as_him, at_terminal, monkeypatch):
    from claudestra.cli import trust as trust_cli

    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.staff_file(B, "two", {HERE: "~/w"})
    home.trust(f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable_id()}\n    autostart: [{A}]\n")
    seen = {}

    def get(self, token=None):
        seen[self] = [v for v, _ in self.choices()]
        raise typer.Exit(0)

    monkeypatch.setattr(trust_cli.STAFFER.__class__, "get", get)
    run(app, [*home.cli_args(), "trust", "autostart", "remove"])
    run(app, [*home.cli_args(), "trust", "autostart", "add"])
    assert sorted(seen.values()) == sorted([[A], [B]])


def portable_id() -> str:
    from claudestra import portable

    return portable.machine_id()


def test_tag_remove_offers_only_what_is_tagged(home: Home, as_him, at_terminal, monkeypatch):
    from claudestra.cli import select

    home.transcript(A, home.folder("w"))
    home.trust(
        f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable_id()}\n"
        "    protected:\n      - folder: ~/lab\n        tags: [machine-bound]\n"
        f"sessions:\n  {A}:\n    tags: [no-trash, no-purge]\n"
    )
    seen = []

    def get(self, token=None):
        seen.append([v for v, _ in self.choices()])
        raise typer.Exit(0)

    monkeypatch.setattr(select.Tagged, "get", get)
    run(app, [*home.cli_args(), "trust", "tag", "remove"])
    assert seen == [["~/lab", A]]
    monkeypatch.setattr(select.OneOf, "get", get)
    run(app, [*home.cli_args(), "trust", "tag", "remove", "--session", A])
    assert seen[-1] == ["no-trash", "no-purge"]
    r = run(app, [*home.cli_args(), "trust", "tag", "list", "--json"])
    assert {"kind": "folder", "folder": "~/lab", "machine": HERE, "tags": ["machine-bound"]} in json.loads(r.output)
