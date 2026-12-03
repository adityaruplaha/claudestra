"""The tmux runner against a real tmux server on its own socket, with a stand-in for claude."""

from __future__ import annotations

import shutil
import time
import uuid
from pathlib import Path

import pytest

from claudestra.caller import Caller, Refused
from claudestra.cli import app
from claudestra.context import Context
from claudestra.runners import tmux as runner

from conftest import HERE, HUMAN, A, B, Home, run

pytestmark = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake = tmp_path / "claude"
    # Records its arguments and environment, then waits; exits on Ctrl-C, as Claude Code does.
    fake.write_text(
        f'#!/bin/sh\necho "$@" > {tmp_path}/argv\nenv > {tmp_path}/env\ntrap "exit 0" INT\nwhile :; do sleep 1; done\n'
    )
    fake.chmod(0o755)
    # The caller's own Claude variables, which must never reach a staffer.
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "caller-session")
    monkeypatch.setattr(runner, "STARTUP_WAIT", 1.0)
    t = runner.Tmux(f"camtest-{uuid.uuid4().hex[:8]}")
    yield t, tmp_path, str(fake)
    t.server.cmd("kill-server")


def _compacting_claude(home: Home, tmp_path: Path, tr: Path) -> tuple[Path, Path]:
    """A stand-in that registers a live session file, idles, records a compaction when it reads /compact,
    and removes its file on Ctrl-C, as Claude Code does on a clean exit."""
    sessions = home.home / ".claude" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / "claude-compacting"
    fake.write_text(f"""#!/bin/sh
start=$(awk '{{print $22}}' /proc/$$/stat)
printf '{{"pid":%s,"sessionId":"%s","procStart":"%s","status":"idle","kind":"interactive","cwd":"%s"}}' $$ "$2" "$start" "$PWD" > {sessions}/$$.json
trap 'rm {sessions}/$$.json; exit 0' INT
printf '\\342\\235\\257 \\n'
while IFS= read -r line; do
  case "$line" in /compact*) printf '{{"type":"system","subtype":"compact_boundary","note":"%s"}}\\n' "$line" >> {tr};; esac
done
""")
    fake.chmod(0o755)
    return fake, sessions


def test_compact_a_stopped_session(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Resumed in tmux, compacted when idle, stopped again, and the plan warns against it."""
    from claudestra.actions import session_wait as wait
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(wait, "POLL", 0.1)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        c = home.acting(HUMAN)
        plans: list[list[str]] = []
        action = Session(A).compact(str(fake), "keep the decisions", timeout=10, socket=socket)
        out = action.perform(lambda plan: plans.append(plan) or True)
        assert plans[0][0].startswith("warning: this starts the session only to compact it")
        assert out[0].startswith("started") and out[1] == f"compacted {A}" and out[2].startswith("stopped")
        assert '"note":"/compact keep the decisions"' in tr.read_text()
        assert t.window(A) is None and not list(sessions.glob("*.json"))
        c._subject = Caller("unscoped", B, "x", 1)
        with pytest.raises(Refused, match="relation to it is none"):
            Session(A).compact(str(fake), socket=socket).perform()
    finally:
        t.server.cmd("kill-server")


def test_compact_a_running_session(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Without claudestra's plugin, /compact is typed into it; with the plugin, the plugin is asked, and
    its refusal is the command's. Either way the session keeps running."""
    import json
    import threading

    from claudestra.actions import session_compact as compact_action
    from claudestra.actions import session_wait as wait
    from claudestra.ops import compact as compact_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, _ = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(wait, "POLL", 0.1)
    monkeypatch.setattr(compact_action, "ANSWER_WAIT", 2.0)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        home.acting(HUMAN)
        Session(A).start(str(fake), socket).perform()
        wait.Wait("it to come up", lambda: compact_ops.status(Context.current().fs, A) == "idle", 10).run()
        pid = Session(A).running_pid
        out = Session(A).compact("", "", timeout=10, socket=socket).perform()
        assert out == [f"compacted {A}"] and tr.read_text().count("compact_boundary") == 1
        assert Session(A).running_pid == pid

        folder = compact_ops.requests()
        folder.mkdir(parents=True)
        (folder / f"{A}.plugin.json").write_text(json.dumps({"pid": pid}))

        def plugin(outcome: str, reason: str = "") -> threading.Thread:
            def answer() -> None:
                while not (req := folder / f"{A}.request.json").exists():
                    time.sleep(0.05)
                body = json.loads(req.read_text())
                assert body["records"] is True and body["force"] is False
                (folder / f"{A}.answer.json").write_text(
                    json.dumps({"id": body["id"], "outcome": outcome, "reason": reason})
                )
                if outcome == "compacting":
                    with tr.open("a") as f:
                        f.write('{"type":"system","subtype":"compact_boundary"}\n')

            th = threading.Thread(target=answer)
            th.start()
            return th

        th = plugin("compacting")
        out = Session(A).compact("", "", timeout=10, socket=socket).perform()
        th.join()
        assert out == [f"compacted {A}", f"the plugin in {A} is compacting it"]
        assert not (folder / f"{A}.request.json").exists()

        th = plugin("skipped", "the context holds only 40000 tokens")
        with pytest.raises(Refused, match="only 40000 tokens"):
            Session(A).compact("", "", timeout=10, socket=socket).perform()
        th.join()
    finally:
        t.server.cmd("kill-server")


@pytest.mark.parametrize(("choice", "compacted"), [("always", True), ("never", False), (None, False)])
def test_stop_compacts_a_running_staffer_first_as_the_user_prefers(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him, choice, compacted
):
    """`compact-before-stop`: always compacts a running staffer before `session stop` stops it, never does
    not, and off a terminal an unchosen preference does not either, since asking is then the session's."""
    from claudestra.actions import session_compact as compact_action
    from claudestra.actions import session_wait as wait
    from claudestra.ops import compact as compact_ops
    from claudestra.ops import preferences
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(wait, "POLL", 0.1)
    monkeypatch.setattr(compact_action, "ANSWER_WAIT", 1.0)
    if choice:
        preferences.save(home.config, "compact-before-stop", choice)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        Context.for_test(home.home, home.config, HUMAN)
        Session(A).start(str(fake), socket).perform()
        wait.Wait("it to come up", lambda: compact_ops.status(Context.current().fs, A) == "idle", 10).run()
        r = run(app, [*home.cli_args(), "session", "stop", "one", "-y", "--socket", socket])
        assert r.exit_code == 0, r.output
        assert ("compact_boundary" in tr.read_text()) is compacted
        assert (f"compacted {A}" in r.output) is compacted and "stopped" in r.output
        assert t.window(A) is None and not list(sessions.glob("*.json"))
    finally:
        t.server.cmd("kill-server")


def test_rotate_stops_an_idle_staffer_after_its_records_turn(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A running, idle staffer is asked for its records turn alone, stopped once it ends with no compaction,
    and rotated. One whose plugin is older, or one in the middle of a turn, is refused and left running."""
    import json
    import threading

    from claudestra.actions import session_wait as wait
    from claudestra.actions import staff_rotate
    from claudestra.ops import compact as compact_ops
    from claudestra.ops import trash as trash_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(wait, "POLL", 0.1)
    monkeypatch.setattr(staff_rotate, "ANSWER_WAIT", 2.0)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        c = home.acting(HUMAN)
        Session(A).start(str(fake), socket).perform()
        wait.Wait("it to come up", lambda: compact_ops.status(c.fs, A) == "idle", 10).run()
        pid = Session(A).running_pid
        folder = compact_ops.requests()
        folder.mkdir(parents=True)
        marker = folder / f"{A}.plugin.json"

        def rotate():
            return c.staffer(A).rotate(str(fake), socket=socket, reason="stale", timeout=10)

        marker.write_text(json.dumps({"pid": pid, "version": "0.5.1"}))
        with pytest.raises(Refused, match="older than 0.5.2"):
            rotate().perform()

        marker.write_text(json.dumps({"pid": pid, "version": "0.5.2"}))
        [live] = sessions.glob("*.json")
        idle = live.read_text()
        live.write_text(idle.replace('"idle"', '"busy"'))
        with pytest.raises(Refused, match="session wait one"):
            rotate().perform()
        live.write_text(idle)

        def plugin() -> None:
            while not (req := folder / f"{A}.request.json").exists():
                time.sleep(0.05)
            body = json.loads(req.read_text())
            assert body["records"] is True and body["compact"] is False
            answer = folder / f"{A}.answer.json"
            answer.write_text(json.dumps({"id": body["id"], "outcome": "recording"}))
            time.sleep(0.3)  # the records turn
            answer.write_text(json.dumps({"id": body["id"], "outcome": "recorded"}))

        plans: list[list[str]] = []
        th = threading.Thread(target=plugin)
        th.start()
        r = rotate()
        out = r.perform(lambda plan: plans.append(plan) or True)
        th.join()
        assert any("bring its records up to date" in line for line in plans[0])
        assert any(line.startswith("would stop") for line in plans[0])
        assert "one brought its records up to date" in out and "stopped" in out and "started" in out
        c.refresh()
        new = c.trust.named("one").session
        assert new != A and A not in c.model.sessions and not tr.exists()
        [(entry, mf)] = trash_ops.entries(c.fs)
        assert mf["session_id"] == A and mf["reason"] == f"rotated to {new}"
        [trashed] = entry.rglob(f"{A}.jsonl")
        assert "compact_boundary" not in trashed.read_text()  # stopped with no compaction
    finally:
        t.server.cmd("kill-server")
