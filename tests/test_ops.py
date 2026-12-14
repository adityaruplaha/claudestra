"""The operations that change things, against fixture homes, a fake /proc, and a second fixture home
standing in for the other machine; including what happens when they fail part way."""

from __future__ import annotations

import dataclasses
import json
import os
import time
from pathlib import Path

import pytest

from claudestra import caller as caller_mod
from claudestra import portable
from claudestra.caller import SESSION_ENV, Origin, identify
from claudestra.errors import Refused
from claudestra.ops import compact as compact_ops
from claudestra.ops import move as move_ops
from claudestra.ops import rewrite, transfer
from claudestra.ops import trash as trash_ops
from claudestra.portable import slug
from claudestra.schema import Manifest
from claudestra.vocabulary import Reply

from conftest import HOST, HUMAN, A, B, C, Home, aged, far_side

# --- the process chain and the login caller ---------------------------------------------------------


BY = HUMAN.describe()  # who a transfer is carried out for, as the other machine's log names them


def send(fs, machines, t, s, lt, dest, copy_memory: bool = False) -> transfer.TransferPlan:
    """Plan a send and carry it out, as `session send` does once its plan is agreed to."""
    return transfer.send(fs, HOST, lt, BY, transfer.plan_send(fs, HOST, machines, t, s, lt, dest, None, copy_memory))


def fetch(fs, machines, t, sid, lt, src, dest, folders, copy_memory: bool = False) -> transfer.TransferPlan:
    """Plan a fetch and carry it out, as `session fetch` does once its plan is agreed to."""
    fetching = transfer.plan_fetch(fs, HOST, machines, t, sid, lt, src, dest, folders, copy_memory)
    return transfer.fetch(fs, HOST, lt, BY, fetching)


def called(fs, terminal: bool) -> Origin:
    """The origin of a call from process 30 of the fixture /proc, at a terminal or not."""
    return dataclasses.replace(Origin.read(fs, 30), terminal=terminal)


def test_identify_from_the_process_chain(home: Home, outside_a_session):
    home.fake_proc(
        [
            (30, 20, "zsh", "/usr/bin/zsh"),
            (20, 10, "claude", "/opt/claude-code/bin/claude"),
            (10, 1, "zsh", "/usr/bin/zsh"),
        ]
    )
    sess = home.home / ".claude" / "sessions"
    sess.mkdir(parents=True, exist_ok=True)
    (sess / "20.json").write_text(
        json.dumps({"pid": 20, "sessionId": A, "procStart": "1020", "cwd": "/x", "kind": "interactive", "name": "mgr"})
    )
    home.trust(f"sessions:\n  {A}:\n    scope: device\n")
    home.staff_file(A, "mgr", {HOST: "~/x"})
    fs, t, _ = home.setup()
    c = identify(fs, HOST, t, called(fs, False))
    assert (c.kind, c.session, c.pid) == ("device", A, 20)
    (home.config / "staff.d" / f"{A}.yaml").rename(home.config / "staff.d" / "x")  # dismissed: its scope waits
    (home.config / "staff-dismissed.d").mkdir()
    (home.config / "staff.d" / "x").rename(home.config / "staff-dismissed.d" / f"{A}.yaml")
    fs, t, _ = home.setup()
    assert not t.errors and identify(fs, HOST, t, called(fs, False)).kind == "unscoped"
    (home.config / "staff-dismissed.d" / f"{A}.yaml").unlink()  # neither on the staff nor dismissed: an error
    fs, t, _ = home.setup()
    assert any("no staff file; hire it, or revoke the scope" in e for e in t.errors)
    (sess / "20.json").unlink()  # a Claude process with no session file is refused, not guessed at
    with pytest.raises(Refused, match="no session file"):
        identify(fs, HOST, t, called(fs, True))


def test_no_claude_and_no_terminal_is_refused(home: Home, outside_a_session):
    home.fake_proc([(30, 1, "bash", "/usr/bin/bash")])
    fs, t, _ = home.setup()
    with pytest.raises(Refused, match="terminal"):
        identify(fs, HOST, t, called(fs, False))
    assert identify(fs, HOST, t, called(fs, True)).kind == "human"


@pytest.mark.parametrize("name", SESSION_ENV)
def test_a_claude_sessions_environment_without_its_process_is_refused(
    home: Home, outside_a_session, monkeypatch: pytest.MonkeyPatch, name: str
):
    """Each variable Claude Code gives a session's children marks a caller that came from one, so with no Claude
    process above it the user's terminal is not believed."""
    home.fake_proc([(30, 1, "bash", "/usr/bin/bash")])
    fs, t, _ = home.setup()
    monkeypatch.setenv(name, "1")
    with pytest.raises(Refused, match="environment"):
        identify(fs, HOST, t, called(fs, True))


@pytest.mark.parametrize("name", ["CLAUDESTRA_CONFIG", "CLAUDE_CONFIG_DIR", "CLAUDE_ANYTHING_ELSE"])
def test_the_user_is_the_user_whatever_else_their_shell_exports(
    home: Home, outside_a_session, monkeypatch: pytest.MonkeyPatch, name: str
):
    """A variable of the user's own that merely starts with CLAUDE, claudestra's own config override among them,
    is not a session's environment."""
    home.fake_proc([(30, 1, "bash", "/usr/bin/bash")])
    fs, t, _ = home.setup()
    monkeypatch.setenv(name, str(home.config))
    assert identify(fs, HOST, t, called(fs, True)).kind == "human"


def test_login_caller_needs_the_units_invocation_and_cgroup(
    home: Home, outside_a_session, monkeypatch: pytest.MonkeyPatch
):
    home.fake_proc([(30, 1, "systemd", "/usr/lib/systemd/systemd")])
    (home.home / "proc" / "self").mkdir()
    cgroup = home.home / "proc" / "self" / "cgroup"
    monkeypatch.setattr(caller_mod, "login_invocation", lambda: "inv-1")
    monkeypatch.setenv("INVOCATION_ID", "inv-1")
    fs, t, _ = home.setup()
    cgroup.write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/run-u7.service\n")
    with pytest.raises(Refused, match="terminal"):  # systemd-run with the unit's ID: another cgroup
        identify(fs, HOST, t, called(fs, False))
    cgroup.write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/claudestra-autostart.service\n")
    assert identify(fs, HOST, t, called(fs, False)).kind == "login"


def test_move_carries_every_store_and_rewrites_cwd(home: Home):
    src, dst = home.folder("old"), home.folder("new")
    (src / "sub").mkdir()
    (dst / "sub").mkdir()
    tr = home.transcript(
        A,
        src,
        [
            {"type": "user", "uuid": "u1", "sessionId": A, "cwd": str(src), "message": {"content": f"look at {src}"}},
            {"type": "user", "uuid": "u2", "sessionId": A, "cwd": str(src / "sub")},
        ],
    )
    with tr.open("ab") as fh:  # a cut tool output: invalid UTF-8 and a lone surrogate escape
        fh.write(b'{"type":"user","cwd":"' + str(src).encode() + b'","x":"\\ud83d"}\n\xff\xfe not json\n')
    sdir = tr.parent / A / "subagents"
    sdir.mkdir(parents=True)
    (sdir / "staffer-a1.jsonl").write_text(json.dumps({"isSidechain": True, "sessionId": A, "cwd": str(src)}) + "\n")
    other = home.projects / slug(home.folder("elsewhere")) / A / "tool-results"
    other.mkdir(parents=True)
    (other / "t1.txt").write_text("x")
    home.staff_file(A, "staffer-a", {HOST: "~/old", "otherhost": "~/far"})
    fs, t, m = home.setup()
    plan = move_ops.plan(fs, HOST, t, m.sessions[A], dst, None)
    assert plan.cwd_changes == {str(src): 3, str(src / "sub"): 1}
    move_ops.apply(fs, HOST, plan)

    new = home.projects / slug(dst)
    assert not tr.exists() and (new / f"{A}.jsonl").exists()
    raw = (new / f"{A}.jsonl").read_bytes()
    assert b"\xff\xfe not json" in raw  # kept byte for byte
    recs = [json.loads(x) for x in raw.split(b"\n")[:3]]
    assert [r["cwd"] for r in recs] == [str(dst), str(dst / "sub"), str(dst)]
    assert str(src) in recs[0]["message"]["content"]  # what was said keeps its paths
    assert json.loads((new / A / "subagents" / "staffer-a1.jsonl").read_text())["cwd"] == str(dst)
    assert (new / A / "tool-results" / "t1.txt").exists() and not other.parent.exists()
    drop = (home.config / "staff.d" / f"{A}.yaml").read_text()
    assert f"{HOST}: ~/new" in drop and "otherhost: ~/far" in drop


def test_move_failing_part_way_puts_everything_back(home: Home, monkeypatch: pytest.MonkeyPatch):
    src, dst = home.folder("old"), home.folder("new")
    tr = home.transcript(A, src)
    (tr.parent / A).mkdir()
    (tr.parent / A / "custom-title.json").write_text("{}")
    before = tr.read_bytes()
    fs, t, m = home.setup()
    plan = move_ops.plan(fs, HOST, t, m.sessions[A], dst, None)
    real = portable.move_into
    calls = []

    def flaky(a, b):
        calls.append(a)
        if len(calls) == 2:
            raise OSError("disk full")
        real(a, b)

    monkeypatch.setattr(portable, "move_into", flaky)
    with pytest.raises(Refused, match="put back"):
        move_ops.apply(fs, HOST, plan)
    monkeypatch.setattr(portable, "move_into", real)
    assert tr.read_bytes() == before and (tr.parent / A / "custom-title.json").exists()
    assert not (home.projects / slug(dst) / f"{A}.jsonl").exists()


def test_move_refusals(home: Home):
    lab, out = home.folder("lab/proj"), home.folder("out")
    home.transcript(A, lab)
    home.staff_file(A, "a", {HOST: "~/lab/proj"})
    home.trust(
        f"machines:\n  {HOST}:\n    home: /h\n    machine_id: x\n    protected:\n      - folder: ~/lab\n        tags: [folder-bound]\n"
    )
    fs, t, m = home.setup()
    with pytest.raises(Refused, match="folder-bound"):
        move_ops.plan(fs, HOST, t, m.sessions[A], out, None)
    move_ops.plan(fs, HOST, t, m.sessions[A], home.folder("lab/other"), None)  # inside: fine


def test_rewrite_survives_bad_encodings(tmp_path: Path):
    f = tmp_path / "t.jsonl"
    f.write_bytes(b'{"cwd":"/a","t":"\\ud83d"}\n\xff\n{"cwd":"/b"}')
    assert rewrite.rewrite_file(f, rewrite.mapper([("/a", "/z")]), None) == {"/a": 1}
    assert f.read_bytes().split(b"\n")[1:] == [b"\xff", b'{"cwd":"/b"}']


# --- trash ----------------------------------------------------------------------------------------


def test_trash_restore_purge(home: Home):
    tr = aged(home.transcript(B, home.folder("w")))
    (fh := home.home / ".claude" / "file-history" / B).mkdir(parents=True)
    (fh / "f@v1").write_text("x")
    fs, t, m = home.setup()
    trash_ops.apply(fs, trash_ops.plan(fs, t, m.sessions[B], recent_minutes=10))
    assert not tr.exists() and not fh.exists()
    trash_ops.restore(trash_ops.plan_restore(fs, B[:8]))
    assert tr.exists() and (fh / "f@v1").exists() and trash_ops.entries(fs) == []

    aged(tr)
    fs, t, m = home.setup()
    entry = trash_ops.apply(fs, trash_ops.plan(fs, t, m.sessions[B], 10))
    os.utime(entry, (0, 0))
    doomed = trash_ops.purgeable(fs, trash_ops.Choice(older_than_days=1))
    assert doomed == [entry]
    trash_ops.purge(fs, doomed)
    assert not entry.exists()


def test_purge_takes_the_entries_named_or_every_one_the_filters_pass(home: Home):
    """Named, by entry or session ID, whatever their age; or filtered by age and by the machine a copy's session
    moved to, from the manifest or, for an entry trashed before manifests recorded it, from its reason."""
    fs, _, _ = home.setup()
    trash = fs.root / portable.TRASH

    def entry(sid: str, **manifest) -> Path:
        e = trash / f"20260101T000000Z-{sid}"
        e.mkdir(parents=True)
        portable.write_manifest(e, {"session_id": sid, "removed_at": "2026-01-01T00:00:00+00:00", **manifest})
        return e

    went = entry(A, reason="sent to Far", moved_to="Far")
    older = entry(B, reason="fetched by Other")  # written before manifests recorded moved_to
    plain = entry(C)
    bare = trash / "20260101T000000Z-no-manifest"
    bare.mkdir()
    for e in (older, plain):
        os.utime(e, (0, 0))
    pick = lambda **kw: trash_ops.purgeable(fs, trash_ops.Choice(**kw))  # noqa: E731

    assert pick(names=(went.name, B[:8], went.name)) == [went, older]  # a name given twice is one entry
    assert pick(names=(bare.name,)) == [bare]  # one without a manifest is named by its entry
    assert pick(moved=True) == [went, older]
    assert pick(moved_to=("far",)) == [went] and pick(moved_to=("far", "other")) == [went, older]
    assert pick(moved=True, older_than_days=1) == [older]  # the filters combine
    assert pick(older_than_days=1) == [older, plain]
    with pytest.raises(Refused, match="not both"):
        pick(names=(went.name,), moved=True)
    with pytest.raises(Refused, match="say which entries"):
        pick()
    with pytest.raises(Refused, match="at least 1 day"):
        pick(older_than_days=0.5, moved=True)
    with pytest.raises(Refused, match="no trash entry"):
        pick(names=("zzzzzzzzzz",))
    assert trash_ops.why(trash_ops.manifest(went)) == "moved to Far by send"
    assert trash_ops.why(trash_ops.manifest(older)) == "moved to Other by fetch"
    assert trash_ops.why(Manifest(reason="failed send")) == "failed send" and trash_ops.why(None) is None
    assert trash_ops.removed_at(None) is None and trash_ops.removed_at(Manifest(removed_at="x")) is None


def test_trash_failing_part_way_then_restore(home: Home, monkeypatch: pytest.MonkeyPatch):
    tr = aged(home.transcript(B, home.folder("w")))
    (fh := home.home / ".claude" / "file-history" / B).mkdir(parents=True)
    fs, t, m = home.setup()
    plan = trash_ops.plan(fs, t, m.sessions[B], 10)
    real = portable.move_into
    calls = []

    def flaky(a, b):
        calls.append(a)
        if len(calls) == 2:
            raise OSError("disk full")
        real(a, b)

    monkeypatch.setattr(portable, "move_into", flaky)
    with pytest.raises(OSError):
        trash_ops.apply(fs, plan)
    monkeypatch.setattr(portable, "move_into", real)
    assert not tr.exists() and fh.exists()  # the first move happened, the manifest records it
    trash_ops.restore(trash_ops.plan_restore(fs, B[:8]))
    assert tr.exists() and fh.exists()


def test_trash_refusals(home: Home):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "a", {HOST: "~/w"})
    fs, t, m = home.setup()
    with pytest.raises(Refused, match="written"):
        trash_ops.plan(fs, t, m.sessions[A], 10)


def test_symlinked_files_are_never_split(home: Home):
    w = home.folder("w")
    ta, tb = aged(home.transcript(A, w)), aged(home.transcript(B, w))
    (real := ta.parent / A / "subagents").mkdir(parents=True)
    (real / "staffer-x.jsonl").write_text("{}\n")
    (linked := tb.parent / B / "subagents").mkdir(parents=True)
    (linked / "staffer-x.jsonl").symlink_to(real / "staffer-x.jsonl")
    fs, t, m = home.setup()
    with pytest.raises(Refused, match="target of the symlink"):
        trash_ops.plan(fs, t, m.sessions[A], 0)
    with pytest.raises(Refused, match="is a symlink"):
        trash_ops.plan(fs, t, m.sessions[B], 0)


# --- send and fetch -----------------------------------------------------------------------------------


def test_send_then_fetch_round_trip(home: Home, tmp_path: Path):
    lt, machines, far_home = far_side(tmp_path)
    (far_home / "dest").mkdir()
    tr = aged(
        home.transcript(
            A, home.folder("work"), [{"type": "user", "uuid": "u", "sessionId": A, "cwd": str(home.home / "work")}]
        )
    )
    home.staff_file(A, "a", {HOST: "~/work", lt.hostname: "~/dest"})
    fs, t, m = home.setup()
    sending = transfer.plan_send(fs, HOST, machines, t, m.sessions[A], lt, None, None)
    assert tr.exists()  # planned, and nothing has moved

    plan = transfer.send(fs, HOST, lt, BY, sending)
    landed = far_home / ".claude" / "projects" / slug(far_home / "dest") / f"{A}.jsonl"
    assert plan.cwd_changes and landed.exists() and not tr.exists()
    assert json.loads(landed.read_text())["cwd"] == str(far_home / "dest")
    [(_, left)] = trash_ops.entries(fs)  # the copy left here records where the session went
    assert left.moved_to == lt.hostname and trash_ops.moved_to(left) == lt.hostname
    assert trash_ops.why(left) == f"moved to {lt.hostname} by send"

    fs, t, _ = home.setup()
    fetch(fs, machines, t, A, lt, None, home.home / "work", t.staff[0].folders)
    assert json.loads(tr.read_text())["cwd"] == str(home.home / "work") and not landed.exists()
    [far_entry] = (far_home / ".claude" / portable.TRASH).iterdir()  # and the one a fetch leaves there
    assert trash_ops.manifest(far_entry).moved_to == HOST
    assert trash_ops.why(trash_ops.manifest(far_entry)) == f"moved to {HOST} by fetch"


def test_send_and_fetch_copy_memory_only_when_asked_adding_what_is_missing(home: Home, tmp_path: Path):
    lt, machines, far_home = far_side(tmp_path)
    (far_home / "dest").mkdir()
    work = home.folder("work")
    aged(home.transcript(A, work, [{"type": "user", "uuid": "u", "sessionId": A, "cwd": str(work)}]))
    home.staff_file(A, "a", {HOST: "~/work", lt.hostname: "~/dest"})
    here_mem = home.projects / slug(work) / "memory"
    here_mem.mkdir(parents=True)
    (here_mem / "MEMORY.md").write_text("index\n")
    there_mem = far_home / ".claude" / "projects" / slug(far_home / "dest") / "memory"
    there_mem.mkdir(parents=True)
    (there_mem / "MEMORY.md").write_text("theirs\n")
    fs, t, m = home.setup()
    with pytest.raises(Refused, match="differs at the destination"):
        send(fs, machines, t, m.sessions[A], lt, None, copy_memory=True)
    (there_mem / "MEMORY.md").unlink()
    plan = send(fs, machines, t, m.sessions[A], lt, None, copy_memory=True)
    assert plan.memory and (there_mem / "MEMORY.md").read_text() == "index\n" and (here_mem / "MEMORY.md").exists()
    (there_mem / "notes.md").write_text("from there\n")
    fs, t, _ = home.setup()
    fetch(fs, machines, t, A, lt, None, work, t.staff[0].folders, copy_memory=True)
    assert (here_mem / "notes.md").read_text() == "from there\n"


def test_send_failing_at_the_push_takes_back_what_arrived(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    lt, machines, far_home = far_side(tmp_path)
    (far_home / "dest").mkdir()
    tr = aged(home.transcript(A, home.folder("work")))
    fs, t, m = home.setup()
    real = lt.push

    def half_push(staging, rels):
        real(staging, rels)
        raise Refused("connection dropped")

    monkeypatch.setattr(lt, "push", half_push)
    with pytest.raises(Refused, match="copy there was moved to its trash"):
        send(fs, machines, t, m.sessions[A], lt, str(far_home / "dest"))
    assert tr.exists() and not list((far_home / ".claude" / "projects").glob(f"*/{A}.jsonl"))


def test_fetch_failing_at_the_far_trash_leaves_nothing_here(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    lt, machines, far_home = far_side(tmp_path)
    (far_home / "src").mkdir()
    far_tr = far_home / ".claude" / "projects" / slug(far_home / "src") / f"{A}.jsonl"
    far_tr.parent.mkdir(parents=True)
    far_tr.write_text(json.dumps({"type": "user", "sessionId": A, "cwd": str(far_home / "src")}) + "\n")
    fs, t, _ = home.setup()
    real = lt.helper
    monkeypatch.setattr(
        lt,
        "helper",
        lambda req: (_ for _ in ()).throw(Refused("ssh dropped")) if req["action"] == "trash" else real(req),
    )
    with pytest.raises(Refused, match="nothing changed"):
        fetch(fs, machines, t, A, lt, str(far_home / "src"), home.folder("here"), {})
    assert far_tr.exists() and not list(home.projects.glob(f"*/{A}.jsonl"))


def test_transfer_refuses_another_machine_or_one_that_accepts_no_connections(home: Home, tmp_path: Path):
    tr = aged(home.transcript(A, home.folder("work")))
    fs, t, m = home.setup()
    lt, wrong, far_home = far_side(tmp_path, machine_id="0" * 32)
    with pytest.raises(Refused, match="far side"):
        transfer.plan_send(fs, HOST, wrong, t, m.sessions[A], lt, str(far_home), None)
    lt, closed, far_home = far_side(tmp_path / "2", ssh=None)
    with pytest.raises(Refused, match="accepts no connections"):
        transfer.plan_send(fs, HOST, closed, t, m.sessions[A], lt, str(far_home), None)
    with pytest.raises(Refused, match="full session ID"):
        transfer.plan_fetch(fs, HOST, closed, t, "", lt, None, None, {})
    assert tr.exists()


def test_move_refuses_what_it_cannot_do(home: Home):
    src, dst = home.folder("old"), home.folder("new")
    home.transcript(A, src)
    fs, t, m = home.setup()
    s = m.sessions[A]
    with pytest.raises(Refused, match="does not map to"):
        move_ops.plan(fs, HOST, t, s, dst, src=dst)
    with pytest.raises(Refused, match="does not exist"):
        move_ops.plan(fs, HOST, t, s, home.home / "missing", None)
    with pytest.raises(Refused, match="already filed under"):
        move_ops.plan(fs, HOST, t, s, src / "x" / "..", None)  # the same folder, written another way
    with pytest.raises(Refused, match="slug is"):
        move_ops.plan(fs, HOST, t, s, home.folder("d/" + "x" * 210), None)
    home.transcript(A, dst)  # a copy already where it would go: now under two slugs
    fs, t, m = home.setup()
    with pytest.raises(Refused, match="filed under 2 slugs"):
        move_ops.plan(fs, HOST, t, m.sessions[A], home.folder("third"), None)


def test_move_refuses_a_transcript_already_at_the_destination_and_clashing_folders(home: Home):
    src, dst = home.folder("old"), home.folder("new")
    tr = home.transcript(A, src)
    (home.projects / slug(dst)).mkdir()
    (tr.parent / A / "tool-results").mkdir(parents=True)
    (tr.parent / A / "tool-results" / "r1.txt").write_text("here")
    elsewhere = home.projects / slug(home.folder("cd"))  # a session that changed directory left results there
    (elsewhere / A / "tool-results").mkdir(parents=True)
    (elsewhere / A / "tool-results" / "r2.txt").write_text("there")
    fs, t, m = home.setup()
    plan = move_ops.plan(fs, HOST, t, m.sessions[A], dst, None)
    target = home.projects / slug(dst) / A  # the first <id>/ folder found is moved there, the other merged into it
    assert sum(b == target for _, b in plan.moves) == 1 and [b for _, b in plan.merges] == [target]
    (elsewhere / A / "tool-results" / "r1.txt").write_text("clash")
    with pytest.raises(Refused, match="both hold tool-results/r1.txt"):
        move_ops.plan(fs, HOST, t, m.sessions[A], dst, None)
    (home.projects / slug(dst) / f"{A}.jsonl").write_text("")
    fs, t, m = home.setup()
    with pytest.raises(Refused):
        move_ops.plan(fs, HOST, t, m.sessions[A], dst, None)


def test_a_session_that_has_not_reported_its_status_yet_is_starting_not_stopped(home: Home):
    """Just started, Claude Code's pid file has no status yet; `session wait` must not take that for stopped."""
    from claudestra.ops import compact as compact_ops

    home.fake_proc([(50, 1, "claude", "/usr/bin/claude")])
    sess = home.home / ".claude" / "sessions"
    sess.mkdir(parents=True, exist_ok=True)
    record = {"pid": 50, "sessionId": A, "procStart": "1050", "kind": "interactive"}
    (sess / "50.json").write_text(json.dumps(record))
    fs, _, _ = home.setup()
    assert compact_ops.status(fs, A) == "starting"
    (sess / "50.json").write_text(json.dumps(record | {"status": "idle"}))
    assert compact_ops.status(fs, A) == "idle"
    assert compact_ops.status(fs, B) is None  # not running


def test_stale_compaction_files_are_pruned(home, tmp_path):
    """A plugin's marker goes once its process is gone, an answer a day after it was given."""
    import json
    import os
    import time

    from claudestra.ops import compact as compact_ops

    fs, _, _ = home.setup()
    folder = compact_ops.requests()
    folder.mkdir(parents=True)
    (fs.proc / "41").mkdir(parents=True)
    (folder / "a.plugin.json").write_text(json.dumps({"pid": 41}))
    (folder / "b.plugin.json").write_text(json.dumps({"pid": 42}))
    (folder / "a.answer.json").write_text("{}")
    old = folder / "b.answer.json"
    old.write_text("{}")
    os.utime(old, (time.time() - 2 * 86400,) * 2)
    gone = compact_ops.prune()
    assert sorted(f.name for f in gone) == ["b.answer.json", "b.plugin.json"]
    assert sorted(f.name for f in folder.iterdir()) == ["a.answer.json", "a.plugin.json"]


# --- small things every operation leans on -----------------------------------------------------------


def test_a_plugin_counts_as_loaded_only_in_its_own_run_and_speaking_a_protocol_claudestra_reads(home: Home):
    """The marker is the plugin's word that it is loaded: for the process it names, and in this protocol or the
    first format, which names none and which the plugins of 0.5.2 to 0.6.2 write. Anything else in its place reads
    as no plugin."""
    home.setup()
    folder = compact_ops.requests()
    folder.mkdir(parents=True)
    marker = folder / f"{A}.plugin.json"
    mine = compact_ops.Marker(pid=7, version="1.2.3")
    for written in (mine.model_dump_json(), '{"pid":7,"version":"0.6.2"}', '{"pid":7,"version":"0.5.2"}'):
        marker.write_text(written)
        assert compact_ops.speaks(A, 7) and not compact_ops.speaks(A, 8)
    for other in (
        mine.model_copy(update={"protocol": compact_ops.PROTOCOL + 1}).model_dump_json(),
        '{"pid":7,"version":"0.5.1"}',  # the first format, from a plugin that compacts where a stop asks it not to
        json.dumps({"protocol": compact_ops.PROTOCOL, "pid": "7"}),  # not a marker
        "{",  # half written
    ):
        marker.write_text(other)
        assert not compact_ops.speaks(A, 7)


def test_an_answer_in_the_first_format_is_read_as_this_protocols(home: Home):
    home.setup()
    folder = compact_ops.requests()
    folder.mkdir(parents=True)
    (folder / f"{A}.answer.json").write_text('{"id":"r1","outcome":"skipped","reason":"too small"}')
    assert compact_ops.answer(A, "r1") == compact_ops.Answer(id="r1", outcome=Reply.SKIPPED, reason="too small")
    (folder / f"{A}.answer.json").write_text('{"protocol":2,"id":"r1","outcome":"skipped"}')
    assert compact_ops.answer(A, "r1") is None


def test_a_request_is_answered_under_its_id_or_refused_once_the_wait_is_over(home: Home, monkeypatch):
    """Asking writes one request, takes it back whatever came of it, and gives the answer under its id; an answer
    to another request, or none in time, is no answer."""
    import threading

    home.setup()
    home.acting(HUMAN)
    folder = compact_ops.requests()
    monkeypatch.setattr(compact_ops, "ANSWER_WAIT", 2.0)

    def plugin(answer_as) -> threading.Thread:
        def run() -> None:
            while not (asked := folder / f"{A}.request.json").exists():
                time.sleep(0.01)
            request = compact_ops.Request.model_validate_json(asked.read_text())
            assert (request.records, request.force, request.compact, request.by) == (
                True,
                False,
                True,
                HUMAN.describe(),
            )
            said = compact_ops.Answer(id=answer_as(request.id), outcome="skipped", reason="too small")
            (folder / f"{A}.answer.json").write_text(said.model_dump_json())

        thread = threading.Thread(target=run)
        thread.start()
        return thread

    answering = plugin(lambda rid: rid)
    answer = compact_ops.ask(A, "", records=True, force=False)
    answering.join()
    assert (answer.outcome, answer.reason) == ("skipped", "too small")
    assert not (folder / f"{A}.request.json").exists()

    answering = plugin(lambda rid: "another")
    with pytest.raises(compact_ops.Unanswered, match="did not answer in 2s"):
        compact_ops.ask(A, "", records=True, force=False)
    answering.join()
    assert not (folder / f"{A}.request.json").exists()


@pytest.mark.parametrize("variable", ["XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"])
def test_an_empty_xdg_variable_is_read_as_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str):
    monkeypatch.setenv(variable, "")
    assert portable.xdg(variable, tmp_path, ".default") == tmp_path / ".default"
    monkeypatch.setenv(variable, str(tmp_path / "set"))
    assert portable.xdg(variable, tmp_path, ".default") == tmp_path / "set"


def test_a_file_is_written_whole_where_it_really_is(tmp_path: Path):
    """A write replaces the file a link points to, keeps its mode, and leaves nothing beside it."""
    real = tmp_path / "kept" / "file"
    real.parent.mkdir()
    real.write_text("old")
    real.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(real)
    portable.atomic_write_text(link, "new")
    assert link.is_symlink() and real.read_text() == "new" and real.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in real.parent.iterdir()] == ["file"]
