"""What the changing commands print, as text and as --json, held to the files in tests/golden/: sessions and scripts
read both, so neither changes by accident. Each scenario is a short run of commands in a world of its own (a dry
run and a real one, one target and several, a refusal, a change already in place), written out once with what
varies from run to run replaced by a name: the temporary folder, this machine, new session IDs, pids and times.

`pytest --write-golden` writes the files again, for a change of output that is meant; the diff is then the review.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from claudestra import portable
from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.ops import guard, unit
from claudestra.vocabulary import Kind

from conftest import HERE, A, B, C, D, Home, aged, far_side, run

GOLDEN = Path(__file__).parent / "golden"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ULID = re.compile(r"\b[0-9A-HJKMNP-TV-Z]{26}\b")
SHORT_ULID = re.compile(r"\b[0-9A-HJKMNP-TV-Z]{8}\b")


class Record:
    """The commands a scenario ran and what each printed, with what varies between runs named."""

    def __init__(self, home: Home, mode: str):
        self.home, self.mode = home, mode
        self.ids: dict[str, str] = {}  # a new session ID or an open item's ID: the name it is written as
        self.out: list[str] = []

    def named(self, text: str) -> str:
        text = re.sub(r"\x1b\[[\d;]*m", "", text)  # colour, which some environments force on a usage error
        text = text.replace(str(self.home.root), "<TMP>").replace(portable.slug(self.home.root), "<TMP>")
        text = text.replace(portable.machine_id(), "<MACHINE-ID>").replace(HERE, "<HOST>")
        text = text.replace(sys.executable, "<PYTHON>")
        for pattern, kind in ((UUID, "UUID"), (ULID, "ULID")):
            for found in pattern.findall(text):
                if found not in (A, B, C, D):
                    self.ids.setdefault(found, f"<{kind}-{len(self.ids) + 1}>")
        for found, name in self.ids.items():
            text = text.replace(found, name).replace(found[:8], f"{name[:-1]}:8>")
        text = SHORT_ULID.sub("<ULID:8>", text)  # an open item not yet made is shown by its ID's end alone
        text = re.sub(r"\d{8}T\d{6}Z", "<STAMP>", text)
        text = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d)?(\.\d+)?([+-]\d\d:?\d\d)?", "<TIME>", text)
        text = re.sub(r"\bpid(\"?:?) \d+", r"pid\1 <PID>", text)
        text = re.sub(r"@\d+", "@<N>", text)
        text = re.sub(r"\d+(\.\d+)? ?(B|kB|MB)\b", "<SIZE>", text)
        text = re.sub(r"(_bytes\": )\d+", r"\1<SIZE>", text)  # a transcript's size varies with the folder's path
        return re.sub(r"\b\d+ (min|s|h|d) ago", r"<AGO>", text)

    def go(self, *args: str, table: bool = False) -> None:
        """Run one command and keep what it printed. A table pads its columns to their widest cell, which varies
        with the temporary folder's name, so a `table` is kept with each run of spaces as two."""
        r = run(app, [*args, *(["--json"] if self.mode == "json" else [])])
        shown = self.named(r.output)
        if table and self.mode == "text":
            shown = re.sub(r"(?<=\S) {2,}", "  ", shown)
        self.out.append(f"$ claudestra {self.named(' '.join(args))}\n[exit {r.exit_code}]\n{shown}")

    def last(self, pattern: re.Pattern[str]) -> str:
        """The newest ID of a kind that a command has printed."""
        return [found for found in self.ids if pattern.fullmatch(found)][-1]

    def text(self) -> str:
        return "\n".join(self.out)


# --- the scenarios ------------------------------------------------------------------------------------


def files(home: Home, record: Record) -> None:
    """A session's files: refiled, renamed, trashed, restored and purged."""
    go = record.go
    w, x = home.folder("w"), home.folder("x")
    aged(home.transcript(A, w))
    aged(home.transcript(B, w))
    aged(home.transcript(C, w))
    home.staff_file(B, "two", {HERE: "~/w"})
    go("session", "move", A, str(x), "--dry-run")
    go("session", "move", A, str(x), "-y")
    go("session", "move", "nosuch", str(x), "-y")
    go("session", "rename", A, "a new name", "--dry-run")
    go("session", "rename", A, "a new name", "-y")
    go("trash", "add", A, "--recent-minutes", "0", "--dry-run")
    go("trash", "add", A, B, C, "--recent-minutes", "0", "-y")  # B is a staffer, so refused; the others go
    go("trash", "list", table=True)
    fs = home.setup()[0]
    entries = sorted(p.name for p in (fs.root / portable.TRASH).iterdir())
    go("trash", "restore", entries[0], "--dry-run")
    go("trash", "restore", entries[0], "-y")
    go("trash", "purge", entries[1], "no-such-entry", "--dry-run")
    go("trash", "purge", entries[1], "no-such-entry", "-y")
    go("trash", "purge", "--older-than", "1", "-y")
    go("log", table=True)


def staff(home: Home, record: Record) -> None:
    """The staff files and trust.yaml: hire, describe, scope, autostart, tags, rotate, history, dismiss."""
    go = record.go
    w = home.folder("w")
    tr = aged(home.transcript(A, w))
    aged(home.transcript(B, w))
    go("staff", "hire", A, "--name", "one", "--description", "the first", "--dry-run")
    go("staff", "hire", A, "--name", "one", "--description", "the first", "-y")
    go("staff", "hire", B, "--name", "one", "--description", "a clash", "-y")
    go("staff", "hire", B, "--name", "two", "-y")
    go("staff", "hire", B, "--name", "two", "--description", "the second", "-y")
    go("staff", "describe", "one", "something else", "--dry-run")
    go("staff", "describe", "one", "something else", "-y")
    go("staff", "describe", "one", "something else", "-y")
    go("staff", "scope", "one", "folder", "--dry-run")
    go("staff", "scope", "one", "folder", "-y")
    go("staff", "scope", "one", "folder", "-y")
    go("staff", "scope", "one")
    go("staff", "autostart", "two", "on", "-y")
    go("staff", "autostart", "two", "on", "-y")
    go("staff", "autostart", "two")
    go("tags", "two", "--add", "no-purge", "--dry-run")
    go("tags", "one", "two", "nobody", "--add", "no-purge", "-y")
    go("tags", str(w), "--set", "no-purge", "-y")
    go("tags", str(w), "--set", "no-purge", "-y")
    go("tags", table=True)
    go("staff", "rotate", "two", "--reason", "full", "--prompt", "carry on", "--recent-minutes", "0", "--dry-run")
    go("staff", "rotate", "two", "--reason", "full", "--prompt", "carry on", "--recent-minutes", "0", "-y")
    go("staff", "rotate", "two", "--cancel", "-y")
    go("staff", "rotate", "two", "--cancel", "-y")
    go("staff", "history", "add", "one", C, "--reason", "before", "--at", "2026-01-02T03:04:05+08:00", "-y")
    with tr.open("a") as fh:  # its title moves on, which its staff file's name has not followed
        fh.write(json.dumps({"type": "custom-title", "customTitle": "one renamed", "sessionId": A}) + "\n")
    go("audit", "names", "--fix", "--dry-run")
    go("audit", "names", "--fix", "-y")
    home.staff_file(D, "far", {"elsewhere": "~/x"})
    go("staff", "local-folder", "list-missing", table=True)
    go("staff", "local-folder", "assign", "far", str(w), "-y")
    go("staff", "local-folder", "remove", "far", "-y")
    go("staff", "dismiss", "far", "--dry-run")
    go("staff", "dismiss", "far", "-y")
    go("staff", "dismiss", "far", "-y")
    go("staff", "list", table=True)
    go("staff", "history", "list", B, table=True)
    go("log", table=True)


def settings(home: Home, record: Record) -> None:
    """What the user alone sets: machines, permissions, preferences, the config's layout, and open items."""
    go = record.go
    w = home.folder("w")
    aged(home.transcript(A, w))
    home.staff_file(A, "one", {HERE: "~/w"})
    go("machine", "add", "elsewhere", "--home", "/home/x", "--machine-id", "0" * 32, "--dry-run")
    go("machine", "add", "elsewhere", "--home", "/home/x", "--machine-id", "0" * 32, "-y")
    go("machine", "list", table=True)
    go("machine", "remove", "elsewhere", "-y")
    go("machine", "remove", "elsewhere", "-y")
    go("permissions", "allow", "session move", "manager", "--dry-run")
    go("permissions", "allow", "session move", "manager", "-y")
    go("permissions", "allow", "session move", "manager", "-y")
    go("permissions", "deny", "session send", "user", "-y")
    go("permissions", "reset", "session move", "-y")
    go("preferences", "set", "compact-when", "every-stop", "--dry-run")
    go("preferences", "set", "compact-when", "every-stop", "-y")
    go("preferences", "set", "compact-when", "sometimes", "-y")
    go("config", "migrate", "--dry-run")
    go("config", "migrate", "-y")
    go("config", "migrate", "-y")
    go("staff", "scope", "one", "folder", "-y")
    go("open-items", "add", "a thing to do", "--manager", "one", "--dry-run")
    go("open-items", "add", "a thing to do", "--manager", "one", "-y")
    item = record.last(ULID)
    go("open-items", "update", item, "--state", "waiting", "--waiting-on", "user", "-y")
    go("open-items", "update", item, "--state", "waiting", "--waiting-on", "user", "-y")
    go("open-items", "list", "one", table=True)
    go("open-items", "delete", item, "--dry-run")
    go("open-items", "delete", item, "-y")
    go("open-items", "delete", item, "-y")
    go("log", table=True)


def installs(home: Home, record: Record) -> None:
    """claudestra's parts on the machine: the login unit, the guard, Remote Control, and taking them out."""
    go = record.go
    go("install", "login-unit", "--dry-run")
    go("install", "login-unit", "-y")
    go("install", "login-unit", "-y")
    go("install", "guard", "--dry-run")
    go("install", "guard", "-y")
    go("install", "guard", "-y")
    home.settings.write_text("{}\n")
    go("install", "remote-control", "--dry-run")
    go("install", "remote-control", "-y")
    go("install", "remote-control", "-y")
    go("uninstall", "--dry-run")
    go("uninstall", "-y")
    go("log", table=True)


def lifecycle(home: Home, record: Record) -> None:
    """Sessions in claudestra's tmux: started, stopped, restarted, typed into and begun, one and several."""
    go = record.go
    w = home.folder("w")
    for sid, name in ((A, "one"), (B, "two")):
        home.transcript(sid, w)
        home.staff_file(sid, name, {HERE: "~/w"})
    home.transcript(C, w)
    go("session", "start", "one", "--dry-run")
    go("session", "start", "one", "two", "-y")
    go("session", "start", "one", "-y")
    go("session", "type", C, "hello", "-y")
    go("session", "stop", "one", "nosuch", "--force", "--dry-run")
    go("session", "stop", "one", C, "--force", "--dry-run")
    go("session", "stop", "one", C, "--force", "-y")
    go("session", "restart", "two", "--force", "--dry-run")
    go("session", "restart", "two", "--force", "-y")
    go("session", "compact", C, "--dry-run")
    go("session", "spawn", str(w), "--name", "three", "--prompt", "begin", "--staff", "--dry-run")
    go("session", "spawn", str(w), "--name", "three", "--prompt", "begin", "--staff", "--description", "new", "-y")
    go("session", "spawn", str(w), "--name", "three", "--prompt", "begin", "--staff", "--description", "new", "-y")
    go("session", "spawn", str(w), "--name", "off the staff", "--model", "opus", "--dry-run")
    go("staff", "rotate", "one", "--reason", "full", "--prompt", "carry on", "--recent-minutes", "0", "-y")
    go("session", "start", "one", "--dry-run")
    go("session", "start", "one", "-y")
    go("session", "stop", "one", "two", "three", "--force", "-y")
    go("autostart", "--dry-run")
    go("staff", "autostart", "two", "on", "-y")
    go("autostart", "--dry-run")
    go("log", table=True)


def between_machines(home: Home, record: Record) -> None:
    """A session sent to another machine and fetched back."""
    go = record.go
    lt, _, far_home = far_side(home.root)
    (far_home / "dest").mkdir()
    work = home.folder("work")
    aged(home.transcript(A, work, [{"type": "user", "uuid": "u", "sessionId": A, "cwd": str(work)}]))
    home.staff_file(A, "a", {HERE: "~/work"})
    home.transport = lambda conf: lt
    home.trust((home.config / "trust.yaml").read_text() + "    ssh: stand-in\n")
    go("session", "send", A, "nowhere", "-y")
    go("session", "send", A, HERE, "--to", str(far_home / "dest"), "--dry-run")
    go("session", "send", A, HERE, "--to", str(far_home / "dest"), "-y")  # off a terminal, its ID cannot be typed
    # At a terminal the user is first offered the migration of the staff file above, which this test wrote by
    # hand, and declines; then types the session's full ID.
    home.prompter.terminal = True
    home.prompter.every("confirm", False)
    home.prompter.every("text", A)
    go("session", "send", A, HERE, "--to", str(far_home / "dest"), "-y")
    home.prompter.terminal = False
    go("session", "fetch", A, HERE, "--from", str(far_home / "dest"), "--to", str(work), "--dry-run")
    go("session", "fetch", A, HERE, "--from", str(far_home / "dest"), "--to", str(work), "-y")
    go("session", "fetch", A, HERE, "--from", str(far_home / "dest"), "--to", str(work), "-y")
    go("trash", "purge", "--moved", "--dry-run")
    go("trash", "purge", "--moved", "-y")
    go("log", table=True)


def refused(home: Home, record: Record) -> None:
    """A caller with no scope, a config with errors, and a command line that does not parse."""
    go = record.go
    w = home.folder("w")
    aged(home.transcript(A, w))
    aged(home.transcript(C, w))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.transcript(B, w)
    home.staff_file(B, "x", {HERE: "~/w"})
    home.caller = Caller(Kind.UNSCOPED, B, "x")
    go("session", "move", A, str(home.folder("x")), "-y")
    go("trash", "add", C, "--recent-minutes", "0", "-y")
    go("session", "stop", "one", "-y")
    go("session", "rename", A, "another", "-y")
    go("staff", "scope", "one", "device", "-y")
    go("staff", "rotate", "one", "--reason", "r", "--prompt", "p", "-y")
    go("staff", "dismiss", "nobody", "-y")
    go("session", "show", "nosuch")
    go("session", "start", "one", "--claude", "/bin/sh", "-y")
    go("session", "spawn", str(w), "--name", "n", "--prompt", "p", "--claude", "/bin/sh", "-y")
    go("session", "spawn", str(w), "--name", "n", "--prompt", "p", "-y")
    go("session", "fetch", A, "nowhere", "-y")
    go("install", "login-unit", "-y")
    go("trash", "purge", "--older-than", "1", "-y")
    go("session", "move", A)
    go("session", "nosuchcommand")
    go("install", "guard", "--print")
    go("install", "completion", "tcsh", "--print")
    home.caller = Caller(Kind.HUMAN)
    home.settings.write_text("{}\n")  # Remote Control off, which a start needs on
    go("session", "start", "one", "-y")
    go("session", "start", "one", "x", "-y")
    go("session", "spawn", str(w), "--name", "n", "--prompt", "p", "-y")
    go("session", "move", A, str(home.folder("x")), "--dry-run")
    home.trust((home.config / "trust.yaml").read_text() + "nonsense: true\n")
    go("session", "move", A, str(home.folder("x")), "-y")
    go("trash", "add", A, C, "--recent-minutes", "0", "-y")
    go("staff", "scope", "one", "folder", "-y")
    go("install", "guard", "--dry-run")
    go("session", "list", table=True)


SCENARIOS = [files, staff, settings, installs, lifecycle, between_machines, refused]


@pytest.mark.parametrize("mode", ["text", "json"])
@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
def test_the_commands_print_what_they_always_have(
    scenario,
    mode: str,
    home: Home,
    as_the_user,
    server,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
):
    monkeypatch.setattr(guard, "MANAGED", home.root / "etc")  # managed settings are never /etc's
    # The unit records where claudestra and claude are installed, which is this machine's own business.
    monkeypatch.setattr(unit.shutil, "which", lambda name: f"/opt/bin/{name}")
    record = Record(home, mode)
    scenario(home, record)
    golden = GOLDEN / f"{scenario.__name__}.{mode}.txt"
    if request.config.getoption("--write-golden"):
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(record.text())
    assert record.text() == golden.read_text()
