"""Staffers running an older Claude Code than claudestra would start: marked in `session list` and `session show`,
and restarted by `session restart --outdated`, which leaves alone one written within --recent-minutes."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path

import pytest

from claudestra.cli import app
from claudestra.ops import claude_version
from claudestra.runners import tmux as runner

from conftest import HERE, A, B, C, Home, run

needs_tmux = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")


def _claude(home: Home, tmp_path: Path, version: str) -> Path:
    """A stand-in for one Claude Code version: answers --version, and otherwise registers a live session file
    carrying its version, idles, and removes the file on Ctrl-C, as Claude Code does on a clean exit."""
    sessions = home.home / ".claude" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / f"claude-{version}"
    fake.write_text(f"""#!/bin/sh
if [ "$1" = --version ]; then echo "{version} (Claude Code)"; exit 0; fi
start=$(awk '{{print $22}}' /proc/$$/stat)
printf '{{"pid":%s,"sessionId":"%s","procStart":"%s","status":"idle","kind":"interactive","cwd":"%s","version":"{version}"}}' $$ "$2" "$start" "$PWD" > {sessions}/$$.json
trap 'rm {sessions}/$$.json; exit 0' INT
printf '\\342\\235\\257 \\n'
while :; do sleep 1; done
""")
    fake.chmod(0o755)
    return fake


@pytest.mark.parametrize(
    ("running", "newest", "older"),
    [
        ("2.1.99", "2.1.100", True),
        ("2.1.100", "2.1.99", False),
        ("2.1.100", "2.1.100", False),
        ("2.0.9", "2.1.0", True),
        (None, "2.1.100", False),
        ("2.1.99", None, False),
    ],
)
def test_versions_compare_as_numbers_and_an_unknown_one_is_never_older(running, newest, older):
    assert claude_version.older(running, newest) is older


def test_a_claude_s_version_is_what_it_reports(home: Home, tmp_path: Path):
    assert claude_version.of(str(_claude(home, tmp_path, "2.1.100"))) == "2.1.100"
    assert claude_version.of(str(tmp_path / "missing")) is None


@needs_tmux
def test_restart_outdated_restarts_only_staffers_on_an_older_claude_and_leaves_a_recent_one(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him
):
    old, new = _claude(home, tmp_path, "2.1.99"), _claude(home, tmp_path, "2.1.100")
    stale = time.time() - 3600
    for sid, name in ((A, "old"), (B, "current"), (C, "busy")):
        tr = home.transcript(sid, home.folder(name))
        home.staff_file(sid, name, {HERE: f"~/{name}"})
        if sid != C:  # C was written just now, so may be in use
            os.utime(tr, (stale, stale))
    monkeypatch.setattr(runner, "STARTUP_WAIT", 1.0)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        for name, exe in (("old", old), ("current", new), ("busy", old)):
            r = run(app, [*home.cli_args(), "session", "start", name, "-y", "--socket", socket, "--claude", str(exe)])
            assert r.exit_code == 0, r.output

        monkeypatch.setattr(claude_version, "current", lambda exe=None: "2.1.100")
        r = run(app, [*home.cli_args(), "session", "list", "--json"])
        marked = {s["staffer"]: (s["claude_versions"], s["outdated"]) for s in json.loads(r.output) if s.get("staffer")}
        assert marked == {"old": (["2.1.99"], True), "current": (["2.1.100"], False), "busy": (["2.1.99"], True)}
        r = run(app, [*home.cli_args(), "session", "show", "old", "--json"])
        assert json.loads(r.output)["outdated"] is True

        args = ["session", "restart", "--outdated", "-y", "--json", "--socket", socket, "--claude", str(new)]
        r = run(app, [*home.cli_args(), *args])
        changes = {ch["target"]: ch for ch in json.loads(r.output)["changes"]}
        assert set(changes) == {"old", "busy"} and r.exit_code == 1  # the refusal is reported
        assert changes["old"]["done"] and not changes["old"]["refused"]
        assert "min ago; it may be in use" in changes["busy"]["refused"]
        r = run(app, [*home.cli_args(), "session", "list", "--json"])
        versions = {s["staffer"]: s["claude_versions"] for s in json.loads(r.output) if s.get("staffer")}
        assert versions == {"old": ["2.1.100"], "current": ["2.1.100"], "busy": ["2.1.99"]}

        r = run(app, [*home.cli_args(), *args, "--recent-minutes", "0"])
        assert r.exit_code == 0 and [ch["target"] for ch in json.loads(r.output)["changes"]] == ["busy"]
        r = run(
            app, [*home.cli_args(), "session", "restart", "--outdated", "-y", "--socket", socket, "--claude", str(new)]
        )
        assert r.exit_code == 0 and "no running staffer is on a Claude Code older than 2.1.100" in r.output
    finally:
        t.server.cmd("kill-server")
