"""The tmux runner against a real tmux server on its own socket, with a stand-in for claude."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest

from claudestra.actions.session_compact import Compact
from claudestra.actions.session_start import Start
from claudestra.actions.staff_rotate import Rotate
from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.plan import Plan
from claudestra.session import Staffer

from conftest import HERE, HUMAN, A, B, Home, run

pytestmark = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")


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
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    t = home.tmux
    home.acting(HUMAN)
    plans: list[Plan] = []
    Context.current().claude = str(fake)
    action = Compact(Session(A), instructions="keep the decisions", timeout=10)
    out = action.perform(lambda plan: plans.append(plan) or True).lines
    assert plans[0].lines[0].startswith("warning: this starts the session only to compact it")
    assert out[0].startswith("started") and out[1] == f"compacted {A}" and out[2].startswith("stopped")
    assert '"note":"/compact keep the decisions"' in tr.read_text()
    assert t.window(A) is None and not list(sessions.glob("*.json"))
    home.acting(Caller("unscoped", B, "x", 1))
    with pytest.raises(Refused, match="relation to it is none"):
        Context.current().claude = str(fake)
        Compact(Session(A)).perform()


def test_compact_a_running_session(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Without claudestra's plugin, /compact is typed into it; with the plugin, the plugin is asked, and
    its refusal is the command's. Either way the session keeps running."""
    import threading

    from claudestra.actions.steps import wait_for
    from claudestra.ops import compact as compact_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, _ = _compacting_claude(home, tmp_path, tr)
    monkeypatch.setattr(compact_ops, "ANSWER_WAIT", 2.0)
    home.acting(HUMAN)
    Context.current().claude = str(fake)
    Start(Session(A)).perform()
    wait_for("it to come up", lambda: compact_ops.status(Context.current().fs, A) == "idle", 100)
    pid = Session(A).running_pid
    out = Compact(Session(A), instructions="", timeout=10).perform()
    assert out.lines == (f"compacted {A}",) and tr.read_text().count("compact_boundary") == 1
    assert Session(A).running_pid == pid

    folder = compact_ops.requests()
    folder.mkdir(parents=True)
    (folder / f"{A}.plugin.json").write_text(compact_ops.Marker(pid=pid, version="0.0.0").model_dump_json())

    def plugin(outcome: str, reason: str | None = None) -> threading.Thread:
        def answer() -> None:
            while not (req := folder / f"{A}.request.json").exists():
                time.sleep(0.05)
            asked = compact_ops.Request.model_validate_json(req.read_text())
            assert asked.records is True and asked.force is False
            (folder / f"{A}.answer.json").write_text(
                compact_ops.Answer(id=asked.id, outcome=outcome, reason=reason).model_dump_json()
            )
            if outcome == "compacting":
                with tr.open("a") as f:
                    f.write('{"type":"system","subtype":"compact_boundary"}\n')

        th = threading.Thread(target=answer)
        th.start()
        return th

    th = plugin("compacting")
    out = Compact(Session(A), instructions="", timeout=10).perform()
    th.join()
    assert out.lines == (f"compacted {A}", f"the plugin in {A} is compacting it")
    assert not (folder / f"{A}.request.json").exists()

    th = plugin("skipped", "the context holds only 40000 tokens")
    with pytest.raises(Refused, match="only 40000 tokens"):
        Compact(Session(A), instructions="", timeout=10).perform()
    th.join()


def test_stop_without_the_plugin_notes_the_records_and_a_rotation_waits_for_the_restart_that_carries_it_out(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user
):
    """`session stop` stops a running staffer whose plugin is missing, saying its records were not brought up to
    date, with no compaction; `staff rotate` refuses it while it runs and logs once it is stopped; `session
    restart` then begins its new session in place of resuming it."""
    from claudestra.actions.steps import wait_for
    from claudestra.ops import compact as compact_ops
    from claudestra.ops import trash as trash_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    t = home.tmux
    c = home.acting(HUMAN)
    Context.current().claude = str(fake)
    Start(Session(A)).perform()
    wait_for("it to come up", lambda: compact_ops.status(c.fs, A) == "idle", 100)
    with pytest.raises(Refused, match="stop it first"):
        Rotate(Staffer.find(A), prompt="b", reason="r").perform()
    r = run(app, ["session", "stop", "one", "-y"])
    assert r.exit_code == 0, r.output
    assert "stopped" in r.output and "compact_boundary" not in tr.read_text()
    assert "not brought up to date" in r.output
    assert t.window(A) is None and not list(sessions.glob("*.json"))
    c.refresh()
    Rotate(Staffer.find(A), prompt="pick it up", reason="done", recent_minutes=0).perform()
    args = ["session", "restart", "one", "-y", "--claude", str(fake)]
    r = run(app, args)
    assert r.exit_code == 0, r.output
    c.refresh()
    new = c.trust.named("one").session
    assert new != A and A not in c.model.sessions and t.window(new) is not None
    [(_, mf)] = trash_ops.entries(c.fs)
    assert mf.session_id == A and mf.reason == f"rotated to {new}"


class _Plugin:
    """A stand-in for claudestra's plugin in a running session: registers itself, then answers every request
    claudestra writes, as the plugin does: the records turn alone with "recording", then "recorded"; a compaction
    with "compacting", recording the compaction in the transcript. With `first_format`, it writes its messages as
    the plugin of release 0.6.2 does, naming no protocol."""

    def __init__(self, sid: str, pid: int, tr: Path, first_format: bool = False):
        import threading

        from claudestra.ops import compact as compact_ops

        self.said = compact_ops
        self.first_format = first_format
        self.folder = compact_ops.requests()
        self.folder.mkdir(parents=True, exist_ok=True)
        marker = (
            json.dumps({"pid": pid, "version": "0.6.2"}, separators=(",", ":"))
            if first_format
            else compact_ops.Marker(pid=pid, version="0.0.0").model_dump_json()
        )
        (self.folder / f"{sid}.plugin.json").write_text(marker)
        self.sid, self.tr, self.asked = sid, tr, []
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._answer, daemon=True)
        self.thread.start()

    def _answer(self) -> None:
        req, ans = self.folder / f"{self.sid}.request.json", self.folder / f"{self.sid}.answer.json"

        def answer(asked, outcome: str) -> None:
            if self.first_format:
                ans.write_text(json.dumps({"id": asked.id, "outcome": outcome}, separators=(",", ":")))
            else:
                ans.write_text(self.said.Answer(id=asked.id, outcome=outcome).model_dump_json())

        while not self.done.is_set():
            if not req.exists():
                time.sleep(0.05)
                continue
            try:
                asked = self.said.Request.model_validate_json(req.read_text())
            except (OSError, ValueError):  # taken back, or being written
                continue
            if asked.id in [a.id for a in self.asked]:
                time.sleep(0.05)
                continue
            self.asked.append(asked)
            if asked.compact:
                answer(asked, "compacting")
                with self.tr.open("a") as f:
                    f.write('{"type":"system","subtype":"compact_boundary"}\n')
            else:
                answer(asked, "recording")
                time.sleep(0.2)
                answer(asked, "recorded")

    def close(self) -> None:
        self.done.set()
        self.thread.join()


def _running(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A staffer running in tmux, idle, with its transcript; returns the context, the transcript and its pid."""
    from claudestra.actions.steps import wait_for
    from claudestra.ops import compact as compact_ops
    from claudestra.session import Session

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    fake, sessions = _compacting_claude(home, tmp_path, tr)
    c = home.acting(HUMAN)
    Context.current().claude = str(fake)
    Start(Session(A)).perform()
    wait_for("it to come up", lambda: compact_ops.status(c.fs, A) == "idle", 100)
    return c, tr, Session(A).running_pid, sessions


def _stop(home: Home, *extra: str):
    return run(app, ["session", "stop", "one", "-y", "--timeout", "10", *extra])


def test_stop_gives_a_running_staffer_its_records_turn_first(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user
):
    """The plugin is asked for the records turn alone; the staffer is stopped once it has ended, uncompacted."""
    t = home.tmux
    _, tr, pid, sessions = _running(home, tmp_path, monkeypatch)
    plugin = _Plugin(A, pid, tr)
    try:
        r = _stop(home)
    finally:
        plugin.close()
    assert r.exit_code == 0, r.output
    assert [asked.compact for asked in plugin.asked] == [False]
    assert "brought its records up to date" in r.output and "stopped" in r.output
    assert "compact_boundary" not in tr.read_text() and t.window(A) is None


@pytest.mark.parametrize("how", ["flag", "preference"])
def test_stop_compacts_after_the_records_turn_when_asked_or_at_every_stop(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user, how: str
):
    """With --compact, or `compact-when` set to `every-stop`, the plugin compacts it (its records turn comes
    first, inside the plugin's compaction), and then it is stopped."""
    from claudestra.ops import preferences as prefs

    t = home.tmux
    _, tr, pid, _ = _running(home, tmp_path, monkeypatch)
    if how == "preference":
        prefs.save(home.config, "compact-when", "every-stop")
    plugin = _Plugin(A, pid, tr)
    try:
        r = _stop(home, *(["--compact"] if how == "flag" else []))
    finally:
        plugin.close()
    assert r.exit_code == 0, r.output
    [asked] = plugin.asked
    assert asked.compact and asked.records is True
    assert tr.read_text().count("compact_boundary") == 1 and t.window(A) is None


def test_stop_refuses_a_staffer_mid_turn_and_force_stops_it_at_once(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user
):
    """A staffer in the middle of a turn cannot have its records turn: the stop is refused, naming `session wait`;
    with --force it is stopped at once, and its plugin is asked nothing."""
    import json

    t = home.tmux
    _, tr, pid, sessions = _running(home, tmp_path, monkeypatch)
    pf = sessions / f"{pid}.json"
    pf.write_text(json.dumps({**json.loads(pf.read_text()), "status": "busy"}))
    plugin = _Plugin(A, pid, tr)
    try:
        r = _stop(home)
        assert r.exit_code != 0 and "session wait one" in r.output and t.window(A) is not None
        r = _stop(home, "--force")
    finally:
        plugin.close()
    assert r.exit_code == 0, r.output
    assert not plugin.asked and t.window(A) is None


def test_stop_of_a_staffer_whose_plugin_speaks_another_protocol_says_its_records_were_not_kept(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user
):
    """A plugin of another protocol than this claudestra's is not asked; the stop goes on, and says so."""
    from claudestra.ops import compact as compact_ops

    t = home.tmux
    _, tr, pid, _ = _running(home, tmp_path, monkeypatch)
    monkeypatch.setattr(compact_ops, "PROTOCOL", compact_ops.PROTOCOL + 1)
    plugin = _Plugin(A, pid, tr)  # its marker carries the protocol the messages are defined with
    try:
        r = _stop(home)
    finally:
        plugin.close()
    assert r.exit_code == 0, r.output
    assert not plugin.asked and "not brought up to date" in r.output and t.window(A) is None


def test_stop_of_a_staffer_whose_plugin_writes_the_first_format_gives_its_records_turn(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user
):
    """A session still running the plugin of release 0.6.2 is asked for its records turn as any other, and its
    answers, which name no protocol, are taken."""
    t = home.tmux
    _, tr, pid, _ = _running(home, tmp_path, monkeypatch)
    plugin = _Plugin(A, pid, tr, first_format=True)
    try:
        r = _stop(home)
    finally:
        plugin.close()
    assert r.exit_code == 0, r.output
    assert [asked.compact for asked in plugin.asked] == [False]
    assert "not brought up to date" not in r.output and t.window(A) is None


def test_restart_gives_its_records_turn_before_it_starts_again(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_the_user
):
    """`session restart` stops as `session stop` does, records turn first, then resumes the same session."""
    t = home.tmux
    c, tr, pid, _ = _running(home, tmp_path, monkeypatch)
    fake = tmp_path / "claude-compacting"
    plugin = _Plugin(A, pid, tr)
    try:
        args = ["session", "restart", "one", "-y", "--timeout", "10", "--claude", str(fake)]
        r = run(app, args)
    finally:
        plugin.close()
    assert r.exit_code == 0, r.output
    assert [asked.compact for asked in plugin.asked] == [False]
    c.refresh()
    assert c.trust.named("one").session == A and t.window(A) is not None
