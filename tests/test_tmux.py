"""The tmux runner against a real tmux server on its own socket, with a stand-in for claude."""

from __future__ import annotations

import shutil
import time
import uuid
from pathlib import Path

import pytest

from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.context import Context
from claudestra.errors import Refused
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


def test_stop_without_the_plugin_notes_the_records_and_a_rotation_waits_for_the_restart_that_carries_it_out(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him
):
    """`session stop` stops a running staffer whose plugin is missing, saying its records were not brought up to
    date, with no compaction; `staff rotate` refuses it while it runs and logs once it is stopped; `session
    restart` then begins its new session in place of resuming it."""
    from claudestra.actions import session_wait as wait
    from claudestra.ops import compact as compact_ops
    from claudestra.ops import trash as trash_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(wait, "POLL", 0.1)
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        c = Context.for_test(home.home, home.config, HUMAN)
        Session(A).start(str(fake), socket).perform()
        wait.Wait("it to come up", lambda: compact_ops.status(c.fs, A) == "idle", 10).run()
        with pytest.raises(Refused, match="stop it first"):
            c.staffer(A).rotate("b", "r").perform()
        r = run(app, [*home.cli_args(), "session", "stop", "one", "-y", "--socket", socket])
        assert r.exit_code == 0, r.output
        assert "stopped" in r.output and "compact_boundary" not in tr.read_text()
        assert "not brought up to date" in r.output
        assert t.window(A) is None and not list(sessions.glob("*.json"))
        c.refresh()
        c.staffer(A).rotate("pick it up", "done", recent_minutes=0).perform()
        args = ["session", "restart", "one", "-y", "--socket", socket, "--claude", str(fake)]
        r = run(app, [*home.cli_args(), *args])
        assert r.exit_code == 0, r.output
        c.refresh()
        new = c.trust.named("one").session
        assert new != A and A not in c.model.sessions and t.window(new) is not None
        [(_, mf)] = trash_ops.entries(c.fs)
        assert mf["session_id"] == A and mf["reason"] == f"rotated to {new}"
    finally:
        t.server.cmd("kill-server")


class _Plugin:
    """A stand-in for claudestra's plugin in a running session: registers itself, then answers every request
    claudestra writes, as the plugin does: the records turn alone with "recording", then "recorded"; a compaction
    with "compacting", recording the compaction in the transcript."""

    def __init__(self, sid: str, pid: int, tr: Path, version: str = "0.6.0"):
        import json
        import threading

        from claudestra.ops import compact as compact_ops

        self.folder = compact_ops.requests()
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{sid}.plugin.json").write_text(json.dumps({"pid": pid, "version": version}))
        self.sid, self.tr, self.asked = sid, tr, []
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._answer, daemon=True)
        self.thread.start()

    def _answer(self) -> None:
        import json

        req, ans = self.folder / f"{self.sid}.request.json", self.folder / f"{self.sid}.answer.json"
        while not self.done.is_set():
            if not req.exists():
                time.sleep(0.05)
                continue
            body = json.loads(req.read_text())
            if body["id"] in [b["id"] for b in self.asked]:
                time.sleep(0.05)
                continue
            self.asked.append(body)
            if body.get("compact", True):
                ans.write_text(json.dumps({"id": body["id"], "outcome": "compacting"}))
                with self.tr.open("a") as f:
                    f.write('{"type":"system","subtype":"compact_boundary"}\n')
            else:
                ans.write_text(json.dumps({"id": body["id"], "outcome": "recording"}))
                time.sleep(0.2)
                ans.write_text(json.dumps({"id": body["id"], "outcome": "recorded"}))

    def close(self) -> None:
        self.done.set()
        self.thread.join()


def _running(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, socket: str):
    """A staffer running in tmux, idle, with its transcript; returns the context, the transcript and its pid."""
    from claudestra.actions import session_wait as wait
    from claudestra.ops import compact as compact_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(wait, "POLL", 0.1)
    c = Context.for_test(home.home, home.config, HUMAN)
    Session(A).start(str(fake), socket).perform()
    wait.Wait("it to come up", lambda: compact_ops.status(c.fs, A) == "idle", 10).run()
    return c, tr, Session(A).running_pid, sessions


def _stop(home: Home, socket: str, *extra: str):
    return run(app, [*home.cli_args(), "session", "stop", "one", "-y", "--socket", socket, "--timeout", "10", *extra])


def test_stop_gives_a_running_staffer_its_records_turn_first(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him
):
    """The plugin is asked for the records turn alone; the staffer is stopped once it has ended, uncompacted."""
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        _, tr, pid, sessions = _running(home, tmp_path, monkeypatch, socket)
        plugin = _Plugin(A, pid, tr)
        try:
            r = _stop(home, socket)
        finally:
            plugin.close()
        assert r.exit_code == 0, r.output
        assert [b.get("compact", True) for b in plugin.asked] == [False]
        assert "brought its records up to date" in r.output and "stopped" in r.output
        assert "compact_boundary" not in tr.read_text() and t.window(A) is None
    finally:
        t.server.cmd("kill-server")


@pytest.mark.parametrize("how", ["flag", "preference"])
def test_stop_compacts_after_the_records_turn_when_asked_or_at_every_stop(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him, how: str
):
    """With --compact, or `compact-when` set to `every-stop`, the plugin compacts it (its records turn comes
    first, inside the plugin's compaction), and then it is stopped."""
    from claudestra.ops import preferences as prefs

    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        _, tr, pid, _ = _running(home, tmp_path, monkeypatch, socket)
        if how == "preference":
            prefs.save(home.config, "compact-when", "every-stop")
        plugin = _Plugin(A, pid, tr)
        try:
            r = _stop(home, socket, *(["--compact"] if how == "flag" else []))
        finally:
            plugin.close()
        assert r.exit_code == 0, r.output
        [asked] = plugin.asked
        assert asked.get("compact", True) and asked["records"] is True
        assert tr.read_text().count("compact_boundary") == 1 and t.window(A) is None
    finally:
        t.server.cmd("kill-server")


def test_stop_refuses_a_staffer_mid_turn_and_force_stops_it_at_once(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him
):
    """A staffer in the middle of a turn cannot have its records turn: the stop is refused, naming `session wait`;
    with --force it is stopped at once, and its plugin is asked nothing."""
    import json

    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        _, tr, pid, sessions = _running(home, tmp_path, monkeypatch, socket)
        pf = sessions / f"{pid}.json"
        pf.write_text(json.dumps({**json.loads(pf.read_text()), "status": "busy"}))
        plugin = _Plugin(A, pid, tr)
        try:
            r = _stop(home, socket)
            assert r.exit_code != 0 and "session wait one" in r.output and t.window(A) is not None
            r = _stop(home, socket, "--force")
        finally:
            plugin.close()
        assert r.exit_code == 0, r.output
        assert not plugin.asked and t.window(A) is None
    finally:
        t.server.cmd("kill-server")


def test_stop_of_a_staffer_whose_plugin_is_too_old_says_its_records_were_not_kept(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him
):
    """A plugin older than the records turn alone is not asked; the stop goes on, and says so."""
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        _, tr, pid, _ = _running(home, tmp_path, monkeypatch, socket)
        plugin = _Plugin(A, pid, tr, version="0.5.1")
        try:
            r = _stop(home, socket)
        finally:
            plugin.close()
        assert r.exit_code == 0, r.output
        assert not plugin.asked and "not brought up to date" in r.output and t.window(A) is None
    finally:
        t.server.cmd("kill-server")


def test_restart_gives_its_records_turn_before_it_starts_again(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_him
):
    """`session restart` stops as `session stop` does, records turn first, then resumes the same session."""
    socket = f"camtest-{uuid.uuid4().hex[:8]}"
    t = runner.Tmux(socket)
    try:
        c, tr, pid, _ = _running(home, tmp_path, monkeypatch, socket)
        fake = tmp_path / "claude-compacting"
        plugin = _Plugin(A, pid, tr)
        try:
            args = ["session", "restart", "one", "-y", "--socket", socket, "--timeout", "10", "--claude", str(fake)]
            r = run(app, [*home.cli_args(), *args])
        finally:
            plugin.close()
        assert r.exit_code == 0, r.output
        assert [b.get("compact", True) for b in plugin.asked] == [False]
        c.refresh()
        assert c.trust.named("one").session == A and t.window(A) is not None
    finally:
        t.server.cmd("kill-server")
