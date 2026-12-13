"""The read side: slugs and redirects, trust and staff files, the model, the audit, the doctor checks."""

from __future__ import annotations

import json

from claudestra import checks
from claudestra.caller import transcript_problem
from claudestra.claude_fs import ClaudeFS
from claudestra.ops import audit
from claudestra.ops import staff as staff_ops
from claudestra.portable import slug
from claudestra.trust import load

from conftest import HOST, A, B, C, Home


def test_slug_is_lossy():
    assert slug("/home/u/a b") == slug("/home/u/a-b") == slug("/home/u/a.b") == "-home-u-a-b"


def test_drop_in_named_by_session(home: Home):
    home.staff_file(A, "one", {HOST: "~/w"})
    (home.config / "staff.d" / "two.yaml").write_text('name: "two"\nfolder: {}\ndescription: x\n')
    home.staff_file(B, "three", {HOST: "~/w"}, extra=f"session: {B}\n")
    t = load(HOST, home.home, home.config)
    assert [a.session for a in t.staff] == [A, B]
    assert t.staff[0].folder == home.home / "w"
    assert any("two.yaml" in e and "full ID" in e for e in t.errors)
    assert any("drop the session key" in e for e in t.errors)


def test_trust_scopes_and_protection(home: Home):
    """A version 1 trust.yaml, read as it is: a protected folder there means folder-bound and no-trash."""
    home.trust(
        f"version: 1\nmachines:\n  {HOST}:\n    home: /h\n    machine_id: x\n    protected:\n      - ~/lab\nsessions:\n  {A}:\n    scope: folder\n  {B}:\n    scope: manager\n"
    )
    t = load(HOST, home.home, home.config)
    assert t.scopes == {A: "folder"}
    assert any(B in e for e in t.errors)
    lab = home.home / "lab"
    assert t.version == 1 and t.tags(lab / "x") == {"folder-bound", "no-trash"}
    assert not t.tags(home.home / "labx")
    # By slug the test errs towards holding: 'lab-x' and 'lab/x' share a slug.
    assert t.tags(None, slug(lab) + "-x")
    assert not t.tags(None, slug(home.home / "other"))
    # A folder named to slip past (one that only shares the tagged folder's slug) still fails
    # the slug test (the review's H2).
    assert t.tags(home.home / "lab.d", slug(lab))


def test_model_names_folders_and_resolve(home: Home):
    w = home.folder("work")
    home.transcript(A, w)
    home.transcript(B, w)
    home.staff_file(A, "staffer-a", {HOST: "~/work"})
    _, _, m = home.setup()
    assert set(m.sessions) == {A, B}
    a = m.sessions[A]
    assert a.folder == w and a.staff_file is not None and a.name == f"name-{A[:4]}"
    assert m.resolve(A[:8]) == [a]
    assert m.resolve(A[:4]) == []  # under 8 characters is never a prefix
    assert m.resolve(f"name-{B[:4]}") == [m.sessions[B]]


def test_folder_must_be_the_one_its_session_is_filed_under(home: Home):
    """Resuming from any other folder forks a session, so a narrower folder is refused;
    and two folders sharing a slug are told apart by the folder the session started in."""
    top = home.folder("course")
    home.folder("course/project-1")
    home.folder("x/a-b")
    home.folder("x/a/b")
    home.transcript(A, top)
    home.transcript(B, top)
    home.transcript(C, home.home / "x/a-b")
    home.staff_file(A, "exact", {HOST: "~/course"})
    home.staff_file(B, "narrow", {HOST: "~/course/project-1"})
    home.staff_file(C, "collides", {HOST: "~/x/a/b"})
    fs = ClaudeFS(home.home)
    t = load(HOST, home.home, home.config)
    assert transcript_problem(fs, HOST, A, t.staff_file(A).folder) is None
    assert "staff file is out of date" in transcript_problem(fs, HOST, B, t.staff_file(B).folder)
    assert "shares a slug" in transcript_problem(fs, HOST, C, t.staff_file(C).folder)


def test_audit_forks_two_homes_orphans_and_redirects(home: Home):
    w, x = home.folder("w"), home.folder("x")
    shared = {
        "type": "user",
        "uuid": "shared-1",
        "sessionId": A,
        "cwd": str(w),
        "origin": {"kind": "human"},
        "message": {"content": "hi"},
    }
    home.transcript(A, w, [shared])
    home.transcript(
        B,
        w,
        [
            dict(shared, sessionId=B),
            {
                "type": "user",
                "uuid": "own-1",
                "sessionId": B,
                "origin": {"kind": "human"},
                "message": {"content": "more"},
            },
        ],
    )
    home.transcript(C, w)
    home.transcript(C, x)
    d = home.projects / slug(w)
    (d / "dddddddd-4444-4444-8444-444444444444").mkdir()
    (d / f"{A}.jsonl.superseded-2026").write_text("")
    (home.home / ".claude" / "file-history" / "eeeeeeee-5555-4555-8555-555555555555").mkdir(parents=True)
    second = home.projects / slug(home.folder("ws/second"))
    second.mkdir()
    (second / ".session-aliases").write_text(str(d))
    gone = home.projects / slug(home.folder("ws/third"))
    gone.mkdir()
    (gone / ".session-aliases").write_text(str(home.projects / "-nowhere"))
    fs, _, m = home.setup()
    forks = audit.forks(fs, m)
    assert {f.subject for f in forks} >= {A, B}
    assert any(f.subject == B and "1 its own, 1 of them typed" in f.detail for f in forks)
    assert [f.subject for f in audit.two_homes(fs, m)] == [C]
    orphans = {f.subject for f in audit.orphans(fs, m)}
    assert f"{slug(w)}/dddddddd-4444-4444-8444-444444444444" in orphans
    assert f"{slug(w)}/{A}.jsonl.superseded-2026" in orphans
    assert "file-history/eeeeeeee-5555-4555-8555-555555555555" in orphans
    assert second.name not in orphans and gone.name not in orphans
    assert [f.subject for f in audit.redirects(fs, m)] == [gone.name]


def test_redirects_are_followed(home: Home):
    first, second = home.folder("ws/first"), home.folder("ws/second")
    tr = home.transcript(A, second, slug_name=slug(first))
    (home.projects / slug(second)).mkdir()
    (home.projects / slug(second) / ".session-aliases").write_text(str(tr.parent))
    home.staff_file(A, "ws staffer", {HOST: "~/ws/second"})
    fs, t, m = home.setup()
    assert fs.filed_slug(second) == slug(first)
    assert m.sessions[A].folder == second
    assert transcript_problem(fs, HOST, A, t.staff_file(A).folder) is None


def test_checks_on_fixture(home: Home):
    w = home.folder("w")
    home.transcript(A, w)
    home.transcript(B, w, [{"type": "user", "uuid": "x", "sessionId": A}, {"type": "brand-new"}])
    fs = ClaudeFS(home.home, proc=home.home / "no-proc")
    _, t, m = home.setup()
    by = {r.name: r for r in checks.run(fs, t, m.machine, ["pid-files", "transcript-ids", "record-types"], deep=True)}
    assert by["pid-files"].status == checks.NA
    assert by["transcript-ids"].status == checks.FAIL
    assert by["record-types"].status == checks.WARN and "brand-new" in by["record-types"].detail
    assert checks.require(fs, t, m.machine, []) == []  # a command that needs no check runs none


def test_subagents_forked_resumed_and_linked(home: Home):
    """Forked subagents open with a fork-context-ref; resumed ones start under an earlier ID; a
    continued session may read a subagent through a symlink (docs/architecture.md §3)."""
    w = home.folder("w")
    ta, tb = home.transcript(A, w), home.transcript(B, w)
    rec = lambda sid: json.dumps({"type": "assistant", "isSidechain": True, "sessionId": sid})  # noqa: E731
    real = ta.parent / A / "subagents"
    real.mkdir(parents=True)
    (real / "staffer-fork.jsonl").write_text(json.dumps({"type": "fork-context-ref"}) + "\n" + rec(A) + "\n")
    (real / "staffer-resumed.jsonl").write_text(f"{rec(C)}\n{rec(A)}\n")
    (real / "staffer-x.jsonl").write_text(rec(B) + "\n")
    linked = tb.parent / B / "subagents"
    linked.mkdir(parents=True)
    (linked / "staffer-x.jsonl").symlink_to(real / "staffer-x.jsonl")
    fs, t, m = home.setup()
    assert checks.run(fs, t, m.machine, ["subagents", "record-types"], deep=True)[0].status == checks.PASS
    sub = audit.subagents(fs, m)
    assert [f.subject for f in sub] == [f"{A}/subagents/staffer-x.jsonl"] and "through a symlink" in sub[0].detail
    assert [f.subject for f in audit.links(fs, m)] == [f"projects/{tb.parent.name}/{B}/subagents/staffer-x.jsonl"]
    (real / "staffer-x.jsonl").unlink()  # a dangling link is reported, never a crash
    fs, t, m = home.setup()
    assert "DANGLING" in audit.links(fs, m)[0].detail
    assert checks.run(fs, t, m.machine, ["subagents"], deep=True)[0].status == checks.PASS


def test_a_bad_entry_says_which_field_and_why_and_costs_no_other(home: Home):
    """What `config check` reports for an entry names the field that failed and the reason, after the wording for
    its section; the entries beside it are still read."""
    home.trust(
        f"machines:\n  {HOST}:\n    home: /h\n    machine_id: m\n    ssh: [not, an, address]\n"
        f"  other:\n    home: /o\n    machine_id: o\n"
        f"sessions:\n  {A}:\n    scope: everything\n  not-a-session-id:\n    scope: folder\n"
    )
    home.staff_file(A, "one", {HOST: "~/w"})
    _, t, _ = home.setup()
    [machine] = [e for e in t.errors if e.startswith(f"trust.yaml: machines: {HOST}: ")]
    assert "must have home and machine_id" in machine and "(ssh: Input should be a valid string)" in machine
    [scope] = [e for e in t.errors if e.startswith(f"trust.yaml: sessions: {A}: ")]
    assert "(scope: Input should be 'device' or 'folder')" in scope
    assert any(e.startswith("trust.yaml: sessions: not-a-session-id: must be a session ID") for e in t.errors)
    assert list(t.machines) == ["other"] and not t.scopes


def test_a_staff_file_is_read_whole_and_written_back_as_it_was(home: Home):
    """What a staff file says is read as it is typed, its history and the rotation it has pending included, with the
    launch settings written beside the rest of the rotation, and writing it again gives the same file."""
    past = "77777777-7777-4777-8777-777777777777"
    f = home.staff_file(
        A,
        "one",
        {HOST: "~/w", "other": "~/elsewhere"},
        f"history:\n- session: {past}\n  rotated: 2026-11-21T14:05:00+08:00\n  reason: gone\n"
        "pending_rotation:\n  reason: a new start\n  brief: carry on\n  model: some-model\n",
    )
    _, t, _ = home.setup()
    [sf] = t.staff
    assert not t.errors and (sf.session, sf.file, sf.folder) == (A, f, home.home / "w")
    assert sf.folders == {HOST: "~/w", "other": "~/elsewhere"} and sf.past_sessions == [past]
    assert sf.history[0].reason == "gone" and t.staffer_now(past) is sf
    pending = sf.pending_rotation
    assert pending is not None and (pending.reason, pending.brief, pending.session) == ("a new start", "carry on", "")
    assert pending.launch.model == "some-model" and pending.launch.options() == ["--model", "some-model"]
    f.write_text(staff_ops.rewritten(sf))
    assert home.setup()[1].staff == [sf]
    assert "model: some-model" in f.read_text() and "launch" not in f.read_text() and "session: ''" not in f.read_text()
