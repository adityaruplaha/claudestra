"""The changing actions on a session: Rename, Type, Start, Stop, and who may take them (permissions.py)."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest

from claudestra.actions import permissions as perm
from claudestra.actions.session_move import Move
from claudestra.actions.session_rename import Rename
from claudestra.actions.session_start import Start
from claudestra.actions.session_stop import Ended, Stop
from claudestra.actions.session_type import Type
from claudestra.actions.staff_describe import Describe
from claudestra.actions.staff_dismiss import Dismiss
from claudestra.actions.staff_hire import Hire
from claudestra.actions.staff_local_folder_assign import AssignLocalFolder
from claudestra.actions.staff_local_folder_remove import RemoveLocalFolder
from claudestra.actions.trash_add import Trash
from claudestra.actions.trash_purge import Purge
from claudestra.actions.trash_restore import Restore
from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.ops import trash as trash_ops
from claudestra.plan import Plan
from claudestra.runners import Cleared, Exited, Running, Stopped, sentence
from claudestra.session import Session, Staffer
from claudestra.vocabulary import Relation, Scope

from conftest import HERE, HUMAN, A, B, C, D, Home, aged, argv, run

R = {
    str(v): getattr(r, "allowed", None) or getattr(r, "kinds", frozenset()) for v, r in perm.matrix().items()
}  # by name

needs_tmux = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")


def no(plan: Plan) -> bool:
    """A go_ahead that only records the plan's lines, as a dry run does."""
    no.plan = plan.lines
    return False


# --- who may: the relation and the table ------------------------------------------------------------


def test_relations_and_the_table(home: Home):
    """Each relation, from the same code as `managed by`, and what the table lets it do."""
    top = home.folder("top")
    for sid, folder in ((A, top), (B, home.folder("top/sub")), (C, home.folder("loose"))):
        home.transcript(sid, folder)
    home.staff_file(A, "mgr", {HERE: "~/top"})
    home.staff_file(B, "inner", {HERE: "~/top/sub"})
    home.staff_file(C, "loose", {HERE: "~/loose"})
    D = "dddddddd-4444-4444-8444-444444444444"
    home.transcript(D, home.folder("plain"))  # a session that is no staffer
    home.acting(HUMAN, {A: "folder"})
    mgr = Caller("folder", A, "mgr", 1, folder=top)
    dev = Caller("device", "eeeeeeee-5555-4555-8555-555555555555", "dev", 1)
    inner, loose, plain, a = Session(B), Session(C), Session(D), Session(A)
    assert perm.relation(HUMAN, inner) == Relation.USER
    assert perm.relation(mgr, inner) == Relation.MANAGER and perm.relation(mgr, loose) == Relation.NONE
    assert perm.relation(mgr, a) == Relation.SELF
    assert perm.relation(dev, a) == Relation.D_MANAGER
    assert perm.relation(dev, inner) == Relation.D_MANAGED and perm.relation(dev, loose) == Relation.D_UNMANAGED
    assert perm.relation(dev, plain) == Relation.D_OTHER
    perm.require_on_session("session start", dev, loose, R["session start"])  # no manager holds it: the device scope's
    with pytest.raises(Refused, match="device over a managed specialist"):
        perm.require_on_session("session start", dev, inner, R["session start"])  # its manager starts it
    perm.require_on_session("session rename", dev, inner, R["session rename"])
    perm.require_on_session("session type", mgr, inner, R["session type"])
    with pytest.raises(Refused, match="may not run trash add on itself"):
        perm.require_on_session("trash add", mgr, a, R["trash add"])
    with pytest.raises(Refused, match="needs one of"):
        perm.require_on_session(
            "session rename", dev, plain, R["session rename"]
        )  # a session that is no staffer: the user's alone


def test_a_manager_has_its_specialist_before_claude_code_writes_the_transcript(home: Home):
    """Spawned, the session has a staff file but no transcript until Claude Code writes one (it may sit at the
    folder-trust prompt); its manager stops and dismisses it all the same. One whose staff file names another
    machine as well may live there, so the file's folder here does not place it under a manager here."""
    top = home.folder("top")
    home.transcript(A, top)
    home.staff_file(A, "mgr", {HERE: "~/top"})
    home.folder("top/sub")
    home.staff_file(B, "new", {HERE: "~/top/sub"})  # spawned, not yet written
    home.staff_file(C, "visitor", {HERE: "~/top/sub", "elsewhere": "~/w"})  # lives elsewhere, a folder here
    home.acting(HUMAN, {A: "folder"})
    mgr = Caller("folder", A, "mgr", 1, folder=top)
    assert perm.relation(mgr, Session(B)) == Relation.MANAGER
    perm.require_on_session("session stop", mgr, Session(B), R["session stop"])
    perm.require_on_session("staff dismiss", mgr, Session(B), R["staff dismiss"])
    assert perm.relation(mgr, Session(C)) == Relation.NONE


def test_the_user_under_claude_is_restricted(home: Home):
    """A Claude process in the chain is restricted mode: what needs the user is refused, whoever the subject is
    taken to be, the user included."""
    home.transcript(A, home.folder("w"))
    c = home.acting(Caller("unscoped", B, "x"))
    assert c.restricted and perm.relation(HUMAN, Session(A)) == Relation.NONE
    with pytest.raises(Refused, match="restricted mode"):
        perm.require_on_session("session rename", HUMAN, Session(A), frozenset({Relation.USER}))
    with pytest.raises(Refused, match="restricted mode"):
        perm.require_kind("trash purge", HUMAN, R["trash purge"])


# --- rename ---------------------------------------------------------------------------------------


def test_rename_a_stopped_session_as_slash_rename_does(home: Home):
    tr = home.transcript(A, home.folder("w"))
    tr.write_bytes(tr.read_bytes().rstrip(b"\n"))  # cut by a crash: no last newline
    home.staff_file(A, "old name", {HERE: "~/w"})
    home.staff_file(B, "taken", {HERE: "~/w"})
    home.acting(HUMAN)
    with pytest.raises(Refused, match="already named"):
        Rename(Session(A), name="taken").perform()
    assert Rename(Session(A), name="  [x] new  ").perform(no) is None and "'name-aaaa' -> '[x] new'" in no.plan[0]
    Rename(Session(A), name="  [x] new  ").perform()
    recs = [json.loads(x) for x in tr.read_text().splitlines()]
    assert recs[-2:] == [
        {"type": "custom-title", "customTitle": "[x] new", "sessionId": A},
        {"type": "agent-name", "agentName": "[x] new", "sessionId": A},
    ]
    assert json.loads((tr.parent / A / "custom-title.json").read_text()) == {"customTitle": "[x] new"}
    assert Session(A).name == "[x] new" and Staffer(A).staff_file.name == "[x] new"


def test_rename_changes_only_the_name_line_of_a_staff_file_claudestra_wrote(home: Home):
    home.transcript(A, home.folder("w"))
    home.acting(HUMAN, {})
    Hire(Session(A), name="old", description="Works on w, with: a colon.").perform()
    f = home.config / "staff.d" / f"{A}.yaml"
    before = f.read_text().splitlines()
    Rename(Session(A), name='say "hi" [x]').perform()
    after = f.read_text().splitlines()
    assert [i for i, (x, y) in enumerate(zip(before, after, strict=True)) if x != y] == [1]
    assert Staffer(A).staff_file.name == 'say "hi" [x]'


def test_a_change_keeps_the_comments_of_a_staff_file_written_by_hand_and_what_it_says(home: Home):
    """Its layout becomes claudestra's, which reads the same; its comments stay until `config migrate`."""
    home.transcript(A, home.folder("w"))
    f = home.config / "staff.d" / f"{A}.yaml"
    f.write_text(
        f'# Written by hand.\nname: "old"\nfolder:\n  {HERE}: ~/w\ndescription: >-\n  Folded over\n  two lines.\n'
    )
    home.acting(HUMAN)
    Rename(Session(A), name="new").perform()
    assert f.read_text().startswith("# Written by hand.\n")
    sf = Staffer(A).staff_file
    assert (sf.name, sf.folders, sf.description) == ("new", {HERE: "~/w"}, "Folded over two lines.")


# --- start and stop -----------------------------------------------------------------------------------


@needs_tmux
def test_start_refuses_without_remote_control(home: Home, server):
    tmp, claude = server
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "[x] one", {HERE: "~/w"})
    home.settings.write_text("{}")
    home.acting(HUMAN)
    with pytest.raises(Refused, match="remote-control"):
        Start(Session(A)).perform()


def test_start_then_stop(home: Home, server, monkeypatch: pytest.MonkeyPatch):
    tmp, claude = server
    # The caller's own Claude variables, which must never reach a staffer.
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "caller-session")
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w"))
    home.staff_file(A, "[x] one", {HERE: "~/w"})
    home.acting(HUMAN)
    one = Session(A)
    assert Start(one).perform(no) is None and no.plan[0].startswith("would start")
    assert sentence(Start(one).perform()).startswith("started   [x] one")
    assert argv(tmp)[:4] == ["--resume", A, "--remote-control", "[x] one"]
    assert not [line for line in (tmp / "env").read_text().splitlines() if line.startswith("CLAUDE")]
    path = next(line for line in (tmp / "env").read_text().splitlines() if line.startswith("PATH="))
    assert path.split("=", 1)[1].split(":")[0] == str(Path(claude).parent)  # claude's folder first
    w = home.tmux.window(A)
    assert w and not w.dead
    assert Start(one).perform() == Running("[x] one")
    assert Stop(one).perform() == Ended((), Stopped("[x] one"))
    assert home.tmux.window(A) is None


@needs_tmux
def test_a_resumed_session_is_given_an_effort_only_when_one_is_asked_for(home: Home, server, as_the_user):
    """A resumed session keeps its model and its effort; `--effort` on a start or a restart sets the effort from
    then on, and no model is ever given to one."""
    tmp, claude = server
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    assert run(app, ["session", "start", "one", "-y"]).exit_code == 0
    assert argv(tmp) == ["--resume", A, "--remote-control", "one"]
    (tmp / "env").unlink()
    r = run(app, ["session", "restart", "one", "--effort", "max", "--force", "-y"])
    assert r.exit_code == 0, r.output
    assert argv(tmp) == ["--resume", A, "--remote-control", "one", "--effort", "max"]
    assert run(app, ["session", "stop", "one", "--force", "-y"]).exit_code == 0
    (tmp / "env").unlink()
    assert run(app, ["session", "start", "one", "--effort", "low", "-y"]).exit_code == 0
    assert argv(tmp) == ["--resume", A, "--remote-control", "one", "--effort", "low"]
    assert run(app, ["session", "start", "one", "--effort", "utmost", "-y"]).exit_code == 2


@needs_tmux
def test_stop_clears_an_exited_window_and_a_dry_run_only_says_so(home: Home, server, tmp_path: Path):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.acting(HUMAN)
    quits = tmp_path / "claude-quits"
    quits.write_text("#!/bin/sh\nexit 0\n")
    quits.chmod(0o755)
    Context.current().claude = str(quits)
    assert isinstance(Start(Session(A)).perform(), Exited)
    assert Stop(Session(A)).perform(no) is None and no.plan[0].startswith("would clear  one")
    assert home.tmux.window(A) is not None
    assert isinstance(Stop(Session(A)).perform().stop, Cleared)
    assert home.tmux.window(A) is None


@needs_tmux
def test_start_any_session_whose_folder_is_known_but_off_the_staff_only_the_user_does(home: Home, server):
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.acting(HUMAN)
    with pytest.raises(Refused, match="reinstall"):
        Context.current().claude = "/nowhere/claude"
        Start(Session(A)).perform()
    with pytest.raises(Refused, match="reinstall"):  # off the staff, but the user's to start: past every check
        Context.current().claude = "/nowhere/claude"
        Start(Session(B)).perform()
    assert Session(B).launch.name == f"name-{B[:4]}" and Staffer(A).launch.name == "one"
    home.acting(Caller("device", C, "d", 1))
    with pytest.raises(Refused, match="device over a session not on the staff"):
        Context.current().claude = "/nowhere/claude"
        Start(Session(B)).perform()
    home.transcript(D, home.folder("v"), [], slug_name="-somewhere-unknown")  # no folder known to file there
    home.acting(HUMAN)
    with pytest.raises(Refused, match="folder .* is filed under is not known"):
        Context.current().claude = "/nowhere/claude"
        Start(Session(D)).perform()


# --- type, and rename by typing ----------------------------------------------------------------------


@needs_tmux
def test_type_and_rename_a_running_staffer(home: Home, tmp_path: Path):
    """Refused while text is typed and unsent; otherwise /rename is typed, and the staff file follows."""
    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.transcript(C, home.home)
    home.staff_file(C, "mgr", {HERE: "~/"})  # the manager over ~/w; a bare ~ is YAML for null
    sessions = home.home / ".claude" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    title = tr.parent / A / "custom-title.json"
    fake = tmp_path / "claude-renaming"
    # A stand-in that registers a live session file, shows a prompt with a dimmed suggestion, and
    # writes custom-title.json when it reads /rename, as Claude Code does.
    fake.write_text(f"""#!/bin/sh
start=$(awk '{{print $22}}' /proc/$$/stat)
printf '{{"pid":%s,"sessionId":"%s","procStart":"%s","status":"idle","kind":"interactive","cwd":"%s"}}' $$ "$2" "$start" "$PWD" > {sessions}/$$.json
trap 'rm {sessions}/$$.json; exit 0' INT
mkdir -p {title.parent}
printf '\\342\\235\\257 \\033[2mpush it\\033[0m\\n'
while IFS= read -r line; do
  case "$line" in /rename\\ *) printf '{{"customTitle":"%s"}}' "${{line#/rename }}" > {title};; esac
  printf '\\342\\235\\257 '
done
""")
    fake.chmod(0o755)
    t = home.tmux
    c = home.acting(HUMAN, {C: "folder"})
    Context.current().claude = str(fake)
    assert sentence(Start(Session(A)).perform()).startswith("started")
    c.refresh()
    w = t.window(A)
    mgr = home.manager(C, "mgr", home.home)
    c = home.acting(mgr)  # its manager types into it, and renames it
    assert Type(Session(A), text="hello").perform(no) is None and f"window {w.id}" in no.plan[0]
    with pytest.raises(Refused, match="one line"):
        Type(Session(A), text="two\nlines").perform()
    c = home.acting(home.manager(B, "f", home.folder("other")))  # a folder scope that does not manage it
    with pytest.raises(Refused, match="relation to it is none"):
        Type(Session(A), text="hello").perform()
    c = home.acting(HUMAN)
    home.keys(w.id, "-l", "half typed")
    time.sleep(0.3)
    with pytest.raises(Refused, match="unsent text"):
        Rename(Session(A), name="[x] two").perform()
    home.keys(w.id, "Enter")
    time.sleep(0.3)
    c = home.acting(mgr)
    Rename(Session(A), name="[x] two").perform()
    assert json.loads(title.read_text()) == {"customTitle": "[x] two"}
    assert Staffer(A).staff_file.name == "[x] two"
    assert t.window(A) is not None  # named by its session ID, so the rename does not lose it
    c = home.acting(HUMAN)
    assert Stop(Session(A)).perform().lines[-1].startswith("stopped")


# --- move, trash, restore and purge -----------------------------------------------------------------


def test_move_trash_and_restore_permissions(home: Home):
    """Moving a staffer is the user's or a device scope's over a manager; a staffer is never trashed;
    restoring is the user's or a device scope's; purging is the user's alone."""
    from conftest import aged

    lab = home.folder("lab")
    aged(home.transcript(A, lab))
    aged(home.transcript(B, home.folder("plain")))  # a session that is no staffer
    home.staff_file(A, "a", {HERE: "~/lab"})
    home.acting(Caller("unscoped", C, "x", 1))
    with pytest.raises(Refused, match="relation to it is none"):
        Move(Session(A), dest=home.folder("elsewhere")).perform()
    home.acting(Caller("device", C, "d", 1))
    with pytest.raises(Refused, match="on the staff; dismiss it first"):
        Trash(Session(A), recent_minutes=0).perform()  # a staffer is dismissed before its session is trashed
    entry = Trash(Session(B), recent_minutes=0).perform()  # a session that is no staffer: a device scope may
    assert entry is not None and not Session(B).here
    home.acting(home.manager(C, "f", lab))
    with pytest.raises(Refused, match="restore is for"):
        Restore(B).perform()
    with pytest.raises(Refused, match="purge is for"):
        Purge(trash_ops.Choice(older_than_days=1)).perform()
    home.acting(Caller("device", C, "d", 1))
    assert Restore(B[:8]).perform().lines and Session(B).here


# --- all or nothing -----------------------------------------------------------------------------------


def test_an_undo_stack_puts_back_newest_first_what_a_failed_operation_did_and_keeps_what_a_finished_one_did():
    from claudestra.ops.common import Undo

    back: list[str] = []
    with Undo() as undo:
        undo.push("one", lambda: back.append("one"))
    assert back == []  # it ended well, so nothing is put back
    with pytest.raises(ValueError, match="no room"), Undo() as undo:
        undo.push("one", lambda: back.append("one"))
        undo.push("two", lambda: back.append("two"))
        raise ValueError("no room")
    assert back == ["two", "one"]

    def stuck() -> None:
        raise OSError("held")

    with pytest.raises(Refused, match="no room; and these could not be undone: two: held"), Undo() as undo:
        undo.push("one", lambda: back.append("again"))
        undo.push("two", stuck)
        raise ValueError("no room")
    assert back[-1] == "again"  # the one before it was still put back


def test_the_fixes_of_an_audit_are_made_all_or_nothing(home: Home, monkeypatch: pytest.MonkeyPatch):
    """Three staffers whose names no longer follow their titles: where the last fix fails, the two before it are
    put back, and one that cannot be put back is said beside the failure, the other still put back."""
    from claudestra.actions.fix_audit import FixAudit
    from claudestra.ops import staff as staff_ops

    for sid, name in ((A, "a"), (B, "b"), (C, "c")):
        tr = home.transcript(sid, home.folder("w"))
        home.staff_file(sid, name, {HERE: "~/w"})
        _retitle(tr, sid, f"{name} renamed")
    home.acting(HUMAN)
    names = lambda: [Staffer(sid).staff_file.name for sid in (A, B, C)]  # noqa: E731
    write, restore = staff_ops.set_name, staff_ops.restore

    def full(file: Path, name: str) -> str | None:
        if file.stem == C:
            raise Refused("the disk is full")
        return write(file, name)

    monkeypatch.setattr(staff_ops, "set_name", full)
    with pytest.raises(Refused, match="the disk is full$"):
        FixAudit(["names"]).perform()
    assert names() == ["a", "b", "c"]

    def held(file: Path, before: str | None) -> None:
        if file.stem == B:
            raise Refused("cannot put it back")
        restore(file, before)

    monkeypatch.setattr(staff_ops, "restore", held)
    with pytest.raises(Refused, match="the disk is full; and these could not be undone: fix-name: cannot put it back"):
        FixAudit(["names"]).perform()
    assert names() == ["a", "b renamed", "c"]  # the first was still put back, after the second could not be
    monkeypatch.setattr(staff_ops, "set_name", write)
    FixAudit(["names"]).perform()
    assert names() == ["a renamed", "b renamed", "c renamed"]


def test_the_login_unit_starts_only_this_machines_autostart_staffers_and_only_through_autostart(home: Home):
    for sid in (A, B):
        home.transcript(sid, home.folder("w"))
    home.staff_file(A, "mgr", {HERE: "~/w"})
    home.staff_file(B, "other", {HERE: "~/w"})
    home.acting(HUMAN)
    home.trust(
        home.config.joinpath("trust.yaml")
        .read_text()
        .replace("    home:", f"    autostart:\n      - {A}\n    home:", 1)
    )
    from claudestra.context import Context

    Context.current().refresh()
    login = Caller("login")
    assert perm.relation(login, Session(A)) == Relation.LOGIN_AUTOSTART
    perm.require_on_session("session start", login, Session(A), R["session start (autostart)"])
    for sid, rule in ((A, "session start"), (B, "session start (autostart)")):
        with pytest.raises(Refused, match="needs one of"):
            perm.require_on_session("session start", login, Session(sid), R[rule])
    with pytest.raises(Refused, match="needs one of"):
        perm.require_on_session("session stop", login, Session(A), R["session stop"])


def test_every_changing_action_declares_who_may_take_it():
    """Each action states its own rule; nothing changing is left without one, and naming the claude to run is a
    rule of its own."""
    assert set(R) == {
        "session start", "session stop", "session type", "session attach", "session compact", "session spawn",
        "session move", "session rename", "session send", "session fetch",
        "staff hire", "staff dismiss", "staff rotate", "staff describe", "staff scope", "staff autostart",
        "staff history add", "staff local-folder assign", "staff local-folder remove", "fix-name",
        "tags", "trash add", "trash restore", "trash purge",
        "open-items add", "open-items update", "open-items delete", "open-items reassign",
        "machine", "permissions", "preferences set", "config migrate",
        "install guard", "install completion", "install login-unit", "install remote-control", "uninstall",
        "audit --fix", "remove-empty-project-folder", "staff rotate (scoped staffer)", "trash purge (moved copies)", "trash purge (rotated sessions)",
        "trash restore (own folder)", "session start (autostart)", "--claude", "autostart",
    }  # fmt: skip
    # the audit's fixes are each authorized as their own verb; an empty project folder holds nothing to lose; the
    # guard and completion only add; restoring a specialist is no one's by default, only a manager's where
    # trust.yaml allows it
    anyones = ("audit --fix", "remove-empty-project-folder", "install guard", "install completion")
    assert all(R[v] for v in R if v not in (*anyones, "trash restore (own folder)"))
    assert R["session send"] == {Relation.USER} and R["trash restore"] == {"human", "device"}


# --- audit --fix --------------------------------------------------------------------------------


def _retitle(tr: Path, sid: str, name: str) -> None:
    """A /rename typed inside the session: the title changes, the staff file does not."""
    with tr.open("a") as fh:
        fh.write(json.dumps({"type": "custom-title", "customTitle": name, "sessionId": sid}) + "\n")


def test_audit_fix_brings_drop_in_names_into_step(home: Home):
    from claudestra.actions.audit import Audit
    from claudestra.actions.fix_audit import FixAudit

    lab = home.folder("lab")
    ta, tb, tc = (home.transcript(sid, home.folder(f"lab/{n}")) for sid, n in ((A, "a"), (B, "b"), (C, "c")))
    home.staff_file(A, "a", {HERE: "~/lab/a"})
    home.staff_file(B, "b", {HERE: "~/lab/b"})
    home.staff_file(C, "c", {HERE: "~/lab/c"})
    _retitle(ta, A, "a renamed")
    _retitle(tb, B, "b renamed")
    _retitle(tc, C, "b")  # would clash with b's staff file name, so it is skipped
    home.acting(Caller("unscoped", A, "a renamed"))  # a staffer fixes its own staff file, and nothing else
    assert {f.subject for f in Audit(["names"]).perform()["names"]} == {A, B, C}
    action = FixAudit()
    assert action.perform(no) is None
    assert "staff file" in no.plan[0] and "'a' -> 'a renamed'" in no.plan[0]
    assert any(f"skip {B}" in line for line in no.plan) and any("already named 'b'" in line for line in no.plan)
    assert len(FixAudit().perform().lines) == 1
    assert Staffer(A).staff_file.name == "a renamed" and Staffer(B).staff_file.name == "b"
    home.acting(HUMAN)
    assert len(FixAudit().perform().lines) == 1  # b now; c still clashes with b's old name until b moves
    assert Staffer(B).staff_file.name == "b renamed"
    assert len(FixAudit().perform().lines) == 1 and Staffer(C).staff_file.name == "b"
    assert Audit(["names"]).perform()["names"] == []
    del lab


def test_audit_fix_removes_an_empty_project_folder_and_undo_makes_it_again(home: Home):
    """A project folder left holding nothing is its own finding; a dry run leaves it, the fix removes it and logs
    the removal under its own verb, and undoing the removal makes the folder again."""
    from claudestra.actions.audit import Audit
    from claudestra.actions.fix_audit import FixAudit
    from claudestra.actions.remove_empty_project_folder import RemoveEmptyProjectFolder
    from claudestra.audit_errors import EmptyProjectFolder
    from claudestra.ops.common import read_log

    empty = home.projects / "-home-u-gone"
    empty.mkdir()
    home.acting(HUMAN)
    [found] = Audit(["orphans"]).perform()["orphans"]
    assert isinstance(found, EmptyProjectFolder) and found.subject == empty.name
    assert FixAudit(["orphans"]).perform(no) is None
    assert no.plan == [f"remove the empty project folder {empty.name}"] and empty.is_dir()
    FixAudit(["orphans"]).perform()
    assert not empty.exists() and Audit(["orphans"]).perform()["orphans"] == []
    assert [(e.action, e.subject) for e in read_log()][-1] == ("remove-empty-project-folder", empty.name)
    empty.mkdir()
    removal = RemoveEmptyProjectFolder(empty.name)
    removal.perform()
    removal.undo()
    assert empty.is_dir() and not any(empty.iterdir())


@pytest.mark.parametrize("left", ["notes.txt", ".hidden", "some-folder/"])
def test_a_project_folder_holding_anything_is_reported_and_left(home: Home, left: str):
    from claudestra.actions.audit import Audit
    from claudestra.actions.fix_audit import FixAudit, fix_of
    from claudestra.actions.remove_empty_project_folder import RemoveEmptyProjectFolder
    from claudestra.audit_errors import Orphan

    folder = home.projects / "-home-u-gone"
    folder.mkdir()
    (folder / left.rstrip("/")).mkdir() if left.endswith("/") else (folder / left).write_text("kept")
    home.acting(HUMAN)
    [found] = Audit(["orphans"]).perform()["orphans"]
    assert isinstance(found, Orphan) and found.subject == folder.name and fix_of(found) is None
    with pytest.raises(Refused, match="not there, or holds something"):
        RemoveEmptyProjectFolder(folder.name).perform()
    FixAudit(["orphans"]).perform()
    assert (folder / left.rstrip("/")).exists()


def test_audit_fix_leaves_the_empty_project_folder_of_a_session_that_runs(home: Home):
    """A session that runs and has not written its transcript yet files it in its folder's project folder, which
    may be empty until then."""
    from claudestra.actions.fix_audit import FixAudit
    from claudestra.portable import slug

    home.transcript(A, home.folder("w"))
    home.staff_file(A, "a", {HERE: "~/w"})
    empty = home.projects / slug(home.home)  # where the caller below runs
    empty.mkdir()
    home.acting(Caller("unscoped", A, "a"))
    FixAudit(["orphans"]).perform()
    assert empty.is_dir()
    assert FixAudit(["orphans"]).perform(no) is None
    assert any(f"skip {empty.name}: session {A} runs in {home.home}" in line for line in no.plan)


# --- claudestra trust ---------------------------------------------------------------------------------


def test_trust_commands_write_their_own_layout_and_undo(home: Home):
    import yaml

    from claudestra.actions.config_show import ConfigShow
    from claudestra.actions.machine import ChangeMachine
    from claudestra.actions.staff_autostart import StaffAutostart
    from claudestra.actions.staff_scope import StaffScope
    from claudestra.actions.tags import Changed, Tags
    from claudestra.context import Context

    home.transcript(A, home.folder("w"))
    home.staff_file(A, "mgr", {HERE: "~/w"})
    home.acting(HUMAN)
    f = home.config / "trust.yaml"
    grant = StaffScope(A, Scope.FOLDER)
    grant.perform()
    text = f.read_text()
    assert text.startswith("# Written by claudestra;") and f"  {A}: # mgr\n    scope: folder" in text
    assert Context.current().trust.scope(A) == "folder"
    StaffAutostart(A, add=True).perform()
    Tags(home.folder("lab"), Changed(add=["machine-bound"])).perform()
    raw = yaml.safe_load(f.read_text())
    assert raw["machines"][HERE]["autostart"] == [A]
    assert raw["machines"][HERE]["protected"] == [{"folder": "~/lab", "tags": ["machine-bound"]}]
    assert f"      - {A} # mgr" in f.read_text() and ConfigShow().perform() == f.read_text()
    with pytest.raises(Refused, match="has folder scope already"):
        StaffScope(A, Scope.FOLDER).perform()
    with pytest.raises(Refused, match="give .* --home and --machine-id"):
        ChangeMachine(add=True, host="far").perform()
    ChangeMachine(add=True, host="far", home=Path("/home/far"), machine_id="abc", ssh="u@far").perform()
    assert yaml.safe_load(f.read_text())["machines"]["far"] == {
        "home": "/home/far",
        "machine_id": "abc",
        "ssh": "u@far",
    }
    StaffScope(A, None).perform()
    assert Context.current().trust.scope(A) is None
    StaffScope(A, Scope.FOLDER).perform()
    home.acting(Caller("device", B, "d", 1))
    with pytest.raises(Refused, match="staff scope needs one of: user"):
        StaffScope(A, None).perform()  # changing trust is the user's, unless the user allows it


def test_audit_errors_are_typed_and_say_whether_they_can_be_fixed(home: Home):
    from claudestra.actions.audit import Audit
    from claudestra.actions.fix_audit import fix_of
    from claudestra.actions.set_staff_name import SetStaffName
    from claudestra.audit_errors import NameMismatch, Orphan

    tr = home.transcript(A, home.folder("w"))
    home.staff_file(A, "a", {HERE: "~/w"})
    _retitle(tr, A, "a renamed")
    (tr.parent / "dddddddd-4444-4444-8444-444444444444").mkdir()  # a session folder with no transcript
    home.acting(HUMAN)
    found = Audit(["names", "orphans"]).perform()
    [mismatch], [orphan] = found["names"], found["orphans"]
    assert isinstance(mismatch, NameMismatch) and isinstance(fix_of(mismatch), SetStaffName)
    assert isinstance(orphan, Orphan) and fix_of(orphan) is None  # left for the user to settle


# --- hire and dismiss ------------------------------------------------------------------------------


def test_hire_writes_the_staff_file_and_dismiss_moves_it_aside_with_its_scope_waiting(home: Home):

    from claudestra.config import STAFF

    w = home.folder("w")
    home.transcript(A, w)
    c = home.acting(HUMAN, {})
    with pytest.raises(Refused, match="description says what it works on"):
        Hire(Session(A)).perform()
    Hire(Session(A), description="Works on w.").perform()
    f = home.config / "staff.d" / f"{A}.yaml"
    assert f.read_text().startswith(STAFF.header) and Staffer(A).staff_name == f"name-{A[:4]}"
    assert Staffer(A).launch.folder == w and Staffer(A).staff_file.description == "Works on w."
    with pytest.raises(Refused, match="on the staff already"):
        Hire(Session(A), description="again").perform()
    with pytest.raises(Refused, match="dismiss it first"):
        Trash(Session(A), recent_minutes=0).perform()
    # A scope, then a dismissal: the scope waits in trust.yaml, and comes back with a rehire.
    home.trust((home.config / "trust.yaml").read_text() + f"sessions:\n  {A}:\n    scope: folder\n")
    c.refresh()
    assert Staffer(A).scope == "folder"
    Dismiss(Staffer(A)).perform()
    assert not f.exists() and (home.config / "staff-dismissed.d" / f"{A}.yaml").exists()
    assert not c.trust.errors and c.trust.scope(A) is None and c.trust.scopes[A] == "folder"
    Hire(Session(A), name="rehired").perform()  # description and folders from the dismissed file
    assert Staffer(A).staff_name == "rehired" and Staffer(A).scope == "folder"
    assert Staffer(A).staff_file.description == "Works on w."
    assert not (home.config / "staff-dismissed.d" / f"{A}.yaml").exists()


def test_who_may_hire_and_dismiss(home: Home):

    top, loose = home.folder("top"), home.folder("loose")
    home.transcript(A, top)
    home.transcript(B, home.folder("top/sub"))
    home.transcript(C, loose)
    home.transcript(D, home.folder("loose/x"))
    home.staff_file(A, "mgr", {HERE: "~/top"})
    c = home.acting(HUMAN, {A: "folder"})
    with pytest.raises(Refused, match="may not run staff hire on itself"):
        c = home.acting(Caller("unscoped", C, "c", 1))
        Hire(Session(C), description="me").perform()
    c = home.acting(Caller("folder", A, "mgr", 1, folder=top))
    Hire(Session(B), description="under mgr").perform()  # a manager hires into its own folder
    with pytest.raises(Refused, match="relation to it is none"):
        Hire(Session(C), description="not its folder").perform()
    c = home.acting(Caller("device", "eeeeeeee-5555-4555-8555-555555555555", "dev", 1))
    with pytest.raises(Refused, match="device over a managed specialist"):
        Dismiss(Staffer(B)).perform()  # under a manager: the manager's to dismiss
    Hire(Session(C), description="loose").perform()  # no manager holds ~/loose: the device scope's
    Dismiss(Staffer(C)).perform()
    with pytest.raises(Refused, match="device over a manager"):
        Dismiss(Staffer(A)).perform()
    c = home.acting(Caller("folder", A, "mgr", 1, folder=top))
    Dismiss(Staffer(B)).perform()
    c = home.acting(HUMAN)
    home.trust((home.config / "trust.yaml").read_text().replace("sessions:", f"    autostart:\n      - {A}\nsessions:"))
    c.refresh()
    with pytest.raises(Refused, match="autostart first"):
        Dismiss(Staffer(A)).perform()


def test_trust_grant_needs_a_staffer(home: Home):
    from claudestra.actions.staff_scope import StaffScope

    home.transcript(A, home.folder("w"))
    home.acting(HUMAN)
    with pytest.raises(Refused, match="not on the staff; a scope is a staffer's"):
        StaffScope(A, Scope.FOLDER).perform()


def test_an_action_must_say_who_may_take_it_what_it_needs_and_how_it_is_undone():
    from claudestra.actions.base import Action, ReadOnlyAction

    with pytest.raises(TypeError, match="does not declare who"):
        type("Nameless", (Action,), {"verb": "nameless"})
    with pytest.raises(TypeError, match="does not declare the doctor checks it needs"):
        type("Careless", (Action,), {"verb": "careless", "who": perm.Anyone()})
    with pytest.raises(TypeError, match="reversible but has no undo"):
        type("OneWay", (Action,), {"verb": "one-way", "who": perm.Anyone(), "needs": [], "reversible": True})
    type("Reading", (ReadOnlyAction,), {"verb": "reading"})  # one that changes nothing runs no checks


def test_attach_never_takes_the_lock(home: Home, monkeypatch: pytest.MonkeyPatch):
    from claudestra.actions.session_attach import Attach
    from claudestra.lock import Lock

    home.acting(HUMAN)
    monkeypatch.setattr(Lock, "held", lambda self, holder: pytest.fail("Attach took the lock"))
    ran = []
    monkeypatch.setattr(Attach, "apply", lambda self, plan: ran.append(1))
    Attach().perform()
    assert ran == [1]


def test_a_staffer_keeps_its_own_description_current(home: Home):
    home.transcript(A, home.folder("w"))
    home.transcript(B, home.folder("w/sub"))
    home.staff_file(A, "mgr", {HERE: "~/w"})
    home.staff_file(B, "spec", {HERE: "~/w/sub"})
    home.acting(Caller("folder", A, "mgr", 1, folder=home.folder("w")), {A: "folder"})
    Describe(Staffer(A), description="Runs the w project.").perform()  # its own
    assert Staffer(A).staff_file.description == "Runs the w project."
    Describe(Staffer(B), description="Something else.").perform()  # its manager states its specialist's work
    assert Staffer(B).staff_file.description == "Something else."
    home.acting(Caller("device", C, "dev", 1))
    with pytest.raises(Refused, match="device over a manager"):
        Describe(Staffer(A), description="Not the device scope's to say.").perform()
    home.acting(Caller("unscoped", B, "spec", 1))
    Describe(Staffer(B), description="  Works on sub.  ").perform()
    assert Staffer(B).staff_file.description == "Works on sub."
    with pytest.raises(Refused, match="already has that description"):
        Describe(Staffer(B), description="Works on sub.").perform()


def test_move_requires_the_jobs_check_since_it_rewrites_job_state():
    from claudestra.actions.session_move import Move

    assert "jobs" in Move.needs and "transcript-ids" in Move.needs


def test_move_copies_the_projects_memory_only_when_asked_and_never_overwrites(home: Home):
    from claudestra.portable import slug as slug_of

    w, x = home.folder("w"), home.folder("x")
    aged(home.transcript(A, w))
    mem_w, mem_x = home.projects / slug_of(w) / "memory", home.projects / slug_of(x) / "memory"
    mem_w.mkdir(parents=True)
    (mem_w / "MEMORY.md").write_text("index\n")
    (mem_w / "a.md").write_text("a\n")
    mem_x.mkdir(parents=True)
    (mem_x / "MEMORY.md").write_text("other index\n")
    home.acting(HUMAN)
    with pytest.raises(Refused, match="differs at the destination in MEMORY.md"):
        Move(Session(A), dest=x, copy_memory=True).perform()
    (mem_x / "MEMORY.md").write_text("index\n")  # the same file there is no conflict
    Move(Session(A), dest=x, copy_memory=True).perform()
    assert (mem_x / "a.md").read_text() == "a\n" and (mem_w / "a.md").exists()  # copied, not moved


def test_a_dotdot_does_not_carry_a_managers_spawn_or_hire_out_of_its_folder(home: Home):
    """A folder given with `..` is normalised before permission is worked out: `~/w/../other` is not in ~/w."""
    from claudestra.actions.session_spawn import Spawn
    from claudestra.actions.staff_hire import Hire

    home.transcript(C, home.folder("w"))
    home.staff_file(C, "mgr", {HERE: "~/w"})
    home.folder("w/sub")
    other = home.folder("other")
    aged(home.transcript(A, other))
    home.acting(Caller("folder", C, "mgr", 1, folder=home.home / "w"), {C: "folder"})
    out = Spawn(str(home.home / "w" / ".." / "other"), "brief", "x", True, "d")
    assert out.folder == other
    out.check()
    with pytest.raises(Refused, match="its relation to it is none"):
        out.authorize()
    inside = Spawn(str(home.home / "w" / "sub" / ".." / "sub"), "brief", "y", True, "d")
    inside.check()
    inside.authorize()
    assert inside.folder == home.home / "w" / "sub"
    with pytest.raises(Refused, match="its relation to it is none"):
        Hire(Session(A), "one", home.home / "w" / ".." / "other", "Works on other.").perform()
    assert not (home.config / "staff.d" / f"{A}.yaml").exists()


# --- local folders, for staffers that live on another machine -------------------------------------


def test_a_local_folder_is_assigned_and_removed_only_for_a_staffer_that_lives_elsewhere(home: Home):
    """The user's and a device scope's; refused for a staffer that lives here, and remove keeps the far folder."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "here", {HERE: "~/w"})
    home.staff_file(B, "far", {"FAR": "~/x"})
    home.staff_file(C, "dev", {HERE: "~/"})
    c = home.acting(HUMAN, {C: "device"})
    v = home.folder("v")
    with pytest.raises(Refused, match="lives on"):
        AssignLocalFolder(Staffer(A), folder=v).perform()
    with pytest.raises(Refused, match="has no folder on"):
        RemoveLocalFolder(Staffer(B)).perform()
    with pytest.raises(Refused, match="not a folder"):
        AssignLocalFolder(Staffer(B), folder=home.home / "nowhere").perform()
    AssignLocalFolder(Staffer(B), folder=v).perform()
    assert Staffer(B).staff_file.folder == v and Staffer(B).staff_file.folders["FAR"] == "~/x"
    with pytest.raises(Refused, match="already has"):
        AssignLocalFolder(Staffer(B), folder=v).perform()
    c = home.acting(Caller("folder", A, "f", 1, home.folder("w")))
    with pytest.raises(Refused, match="may not run staff local-folder remove"):
        RemoveLocalFolder(Staffer(B)).perform()
    c = home.acting(Caller("device", C, "d", 1))
    RemoveLocalFolder(Staffer(B)).perform()
    assert Staffer(B).staff_file.folder is None and Staffer(B).staff_file.folders == {"FAR": "~/x"}
    home.staff_file(D, "only-here", {HERE: "~/v"})  # not yet filed, so it lives where its staff file says
    c.refresh()
    with pytest.raises(Refused, match="lives on"):
        RemoveLocalFolder(Staffer(D)).perform()


# --- residence: a staffer answers to the machine it lives on ------------------------------------------------


def two_machines(home: Home, subject: Caller) -> Context:
    """This machine with its device scope D and a specialist B living here in ~/w/sub; FAR with its device scope
    C and a manager A over ~/w, which also has a folder here."""
    from claudestra import portable

    home.transcript(D, home.folder("dev"))
    home.staff_file(D, "here-dev", {HERE: "~/dev"})
    home.transcript(B, home.folder("w/sub"))
    home.staff_file(B, "here-spec", {HERE: "~/w/sub"})
    home.staff_file(C, "far-dev", {"FAR": "~/"})
    home.staff_file(A, "far-mgr", {"FAR": "~/w", HERE: "~/w"})
    home.trust(
        f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable.machine_id()}\n"
        "  FAR:\n    home: /far\n    machine_id: far-id\n"
        f"sessions:\n  {A}:\n    scope: folder\n  {C}:\n    scope: device\n  {D}:\n    scope: device\n"
    )
    return home.acting(subject)


def test_a_staffer_answers_to_the_machine_it_lives_on_not_one_it_has_a_folder_on(home: Home):
    c = two_machines(home, HUMAN)
    t, here = c.trust, c.model.sessions
    far_mgr, spec = t.staff_file(A), t.staff_file(B)
    assert t.home(far_mgr, here) == "FAR" and t.folder_on(far_mgr, "FAR") == Path("/far/w")
    assert not Staffer(A).resident and Staffer(B).resident
    assert t.boss(far_mgr, here).session == C and Staffer(A).managed_by == "far-dev (device scope)"
    # A manager visiting with a folder here manages nothing here: the specialist answers to this machine's.
    assert Staffer(B).managers == [] and t.boss(spec, here).session == D
    assert [d.session for d in t.device_managers(here)] == [D]


def test_a_device_scope_has_only_the_visitor_relation_over_a_staffer_living_elsewhere(home: Home):
    dev = Caller("device", D, "here-dev", 1)
    two_machines(home, dev)
    assert perm.relation(dev, Session(A)) == Relation.D_VISITOR
    assert perm.relation(dev, Session(B)) == Relation.D_UNMANAGED
    with pytest.raises(Refused, match="relation to it is device over a visitor"):
        Rename(Session(A), name="other").authorize()  # its check would refuse first: no transcript here
    with pytest.raises(Refused, match="relation to it is device over a visitor"):
        Type(Session(A), text="hello").authorize()
    AssignLocalFolder(Staffer(A), folder=home.folder("v")).perform()
    assert Staffer(A).staff_file.folder == home.home / "v"


def test_a_staffer_spawned_but_not_yet_filed_lives_where_its_staff_file_says(home: Home):
    c = two_machines(home, HUMAN)
    home.staff_file("eeeeeeee-5555-4555-8555-555555555555", "new", {HERE: "~/w/sub"})
    c.refresh()
    assert Staffer("eeeeeeee-5555-4555-8555-555555555555").resident


def test_a_running_session_filed_under_two_slugs_is_not_renamed_by_typing(home: Home):
    """Where its title would be written is not known, so the rename is refused before anything is typed."""
    home.transcript(A, home.folder("w"))
    home.transcript(A, home.folder("v"))
    home.proc = home.fake_proc([(30, 1, "claude", "/usr/bin/claude")])
    sessions = home.home / ".claude" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / "30.json").write_text(
        json.dumps({"pid": 30, "sessionId": A, "procStart": "1030", "cwd": "/x", "kind": "interactive"})
    )
    home.acting(HUMAN)
    assert Session(A).runs
    with pytest.raises(Refused, match="filed under 2 slugs"):
        Rename(Session(A), name="another").perform()
