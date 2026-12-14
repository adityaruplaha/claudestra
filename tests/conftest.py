"""What every test shares: the fixture home, which is every test's world (a fake ~/.claude and config folder in a
temporary folder, claudestra's own folders beside them, a tmux server on a socket of its own, a stand-in for the
other machine, and whoever is calling), and the context it builds from them. Tests never read real sessions."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pytest
from typer.testing import CliRunner

from claudestra import checks, config, layouts, portable, proctree
from claudestra.caller import SESSION_ENV, Caller, Origin
from claudestra.claude_fs import ClaudeFS
from claudestra.cli.prompt import Choice, SwitchColumn, Switched, SwitchRow
from claudestra.cli.state import Cli, Given
from claudestra.clock import Clock
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.lock import Lock
from claudestra.model import Machine, Model
from claudestra.ops import trust_file, unit, updates
from claudestra.paths import Paths
from claudestra.portable import slug
from claudestra.runners import tmux as runner
from claudestra.runners.tmux import Tmux
from claudestra.transport import Transport, helper_reply, helper_script
from claudestra.trust import MachineConf, Trust
from claudestra.vocabulary import Kind, Scope

A = "aaaaaaaa-1111-4111-8111-111111111111"
B = "bbbbbbbb-2222-4222-8222-222222222222"
C = "cccccccc-3333-4333-8333-333333333333"
D = "dddddddd-4444-4444-8444-444444444444"
HOST = "testhost"
HERE = socket.gethostname()  # what a context reads as this machine
HUMAN = Caller(Kind.HUMAN)
LOGIN = Caller(Kind.LOGIN)
PROC = Path("/proc")


class LocalTransport(Transport):
    """Another home folder on this disk standing in for the other machine: the helper runs here, as that home's
    user, and files are copied between the two folders."""

    def __init__(self, hostname: str, home: Path):
        self.hostname, self.home = hostname, home

    def helper(self, req: dict) -> dict:
        r = subprocess.run(
            [sys.executable, "-", json.dumps(req)],
            input=helper_script(),
            capture_output=True,
            text=True,
            env={**os.environ, "HOME": str(self.home), "XDG_STATE_HOME": str(self.home / ".local" / "state")},
        )
        return helper_reply(r.stdout, r.stderr, r.returncode)

    def push(self, staging: Path, rels: list[str]) -> None:
        for rel in rels:
            (dst := self.home / ".claude" / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / rel, dst)

    def pull(self, rels: list[str], staging: Path) -> None:
        for rel in rels:
            (dst := staging / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.home / ".claude" / rel, dst)


def no_other_machine(conf: MachineConf) -> Transport:
    raise Refused(f"this test gave its home no way to reach {conf.hostname}")


class Brisk(Clock):
    """A clock on which time passes `RATE` times as fast as on the machine's, and every wait asks its question
    often: a wait for something a stand-in never does is over in a tenth of the time, and one for something it
    does goes on as soon as it has. A test that waits for a real process to do its part allows it `RATE` times
    the seconds it needs."""

    RATE = 10.0

    def now(self) -> float:
        return super().now() * self.RATE

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds / self.RATE)

    def wait_until[T](self, condition: Callable[[], T], seconds: float, poll: float = 0.25) -> T | None:
        return super().wait_until(condition, seconds, min(poll, 0.1))


@dataclass
class Asked:
    """One question the command line asked: its kind (select, select_many, switches, confirm, text, path), its
    message, and what it offered."""

    kind: str
    message: str
    choices: list[Choice]
    columns: tuple[str, ...] = ()
    current: str | None = None
    checked: frozenset[str] = frozenset()
    default: Any = None
    switch_columns: list[SwitchColumn] = field(default_factory=list)  # of a table of switches
    rows: list[SwitchRow] = field(default_factory=list)

    @property
    def values(self) -> list[str]:
        return [value for value, _ in self.choices]


class Scripted:
    """Who answers a test's questions: the answers the test gave, in the order it gave them. An answer is a value,
    or a function of the `Asked` that gives one; None leaves the question unanswered, as Escape does, and "" to
    typed text is Enter alone. A walk through many questions is answered by kind (`every`), once the answers
    given in order have run out. A question with no answer waiting fails the test, as does an answer nothing
    asked for. `terminal` is whether a person is there to ask at all."""

    def __init__(self) -> None:
        self.terminal = False
        self.waiting: list[Any] = []
        self.by_kind: dict[str, Any] = {}
        self.asked: list[Asked] = []
        self.unexpected: list[Asked] = []

    def answer(self, *answers: Any) -> None:
        self.waiting += answers

    def every(self, kind: str, answer: Any) -> None:
        self.by_kind[kind] = answer

    def _ask(self, asked: Asked) -> Any:
        self.asked.append(asked)
        if self.waiting:
            answer = self.waiting.pop(0)
        elif asked.kind in self.by_kind:
            answer = self.by_kind[asked.kind]
        else:
            self.unexpected.append(asked)
            raise AssertionError(f"a question the test gave no answer to: {asked.kind} {asked.message!r}")
        return answer(asked) if callable(answer) else answer

    def interactive(self) -> bool:
        return self.terminal

    def select(self, message: str, choices: list[Choice], columns: tuple[str, ...], current: str | None) -> str | None:
        return self._ask(Asked("select", message, choices, columns, current=current))

    def select_many(
        self, message: str, choices: list[Choice], columns: tuple[str, ...], checked: frozenset[str]
    ) -> list[str] | None:
        return self._ask(Asked("select_many", message, choices, columns, checked=checked))

    def switches(self, message: str, columns: list[SwitchColumn], rows: list[SwitchRow]) -> Switched | None:
        return self._ask(Asked("switches", message, [], switch_columns=columns, rows=rows))

    def confirm(self, message: str, default: bool) -> bool | None:
        return self._ask(Asked("confirm", message, [], default=default))

    def text(self, message: str, default: str) -> str | None:
        answer = self._ask(Asked("text", message, [], default=default))
        return default if answer == "" else answer

    def path(self, message: str, start: Path) -> str | None:
        answer = self._ask(Asked("path", message, [], default=start))
        return str(start) if answer == "" else answer

    def settled(self) -> None:
        """Every question was answered, and every answer asked for."""
        assert not self.unexpected, f"questions the test gave no answer to: {self.unexpected}"
        assert not self.waiting, f"answers no question asked for: {self.waiting}"


class Home:
    """A test's world, and the builder of the context that acts in it. What a test sets here (`caller`,
    `transport`, `claude`, `clock`, `overridden`) is what the next context is made with; `context()` makes one
    and makes it the current one, as one command's process would have it. `prompter` answers the questions the
    command line asks in it, and `cli` is the run of the command line a test is in while it calls the command
    line's own functions; `run` begins one for each command."""

    current: ClassVar[Home]  # the running test's

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.config = root / "config"
        (self.home / ".claude" / "projects").mkdir(parents=True)
        (self.config / "staff.d").mkdir(parents=True)
        self.settings = self.home / ".claude" / "settings.json"
        # claudestra requires it (docs/architecture.md §7.1)
        self.settings.write_text('{"remoteControlAtStartup": true}\n')
        self.paths = Paths(
            config=self.config,
            state=root / "state",
            staging=root / "staging",
            cache=root / "cache",
            unit=root / "systemd" / "user" / portable.UNIT,
        )
        self.clock: Clock = Brisk()
        self.lock = Lock(self.paths.state, wait=0.2)  # a test of a lock held elsewhere is refused soon
        self.tmux = Tmux(f"clost-test-{uuid.uuid4().hex[:8]}", self.clock)  # never the user's own server
        self.prompter = Scripted()
        self.cli = Cli([], self.prompter)
        self.claude: str | None = None  # the claude a start runs, as PATH would give it: a test's stand-in
        self.transport = no_other_machine
        self.caller: Caller = HUMAN  # who calls: the user at a terminal, until a test says otherwise
        # A test of a process chain of its own making gives the /proc that holds it and names the process in it
        # that claudestra would be the child of; the chain is then read as claudestra reads its own.
        self.proc = PROC  # the real one, where the stand-ins for claude run
        self.parent: int | None = None
        self.overridden = False
        self._active = contextlib.ExitStack()

    def close(self) -> None:
        self._active.close()
        self.tmux.kill_server()

    @property
    def projects(self) -> Path:
        return self.home / ".claude" / "projects"

    def folder(self, rel: str) -> Path:
        p = self.home / rel
        p.mkdir(parents=True, exist_ok=True)
        return p

    def transcript(
        self, sid: str, folder: Path, records: list[dict] | None = None, slug_name: str | None = None
    ) -> Path:
        d = self.projects / (slug_name or slug(folder))
        d.mkdir(parents=True, exist_ok=True)
        t = d / f"{sid}.jsonl"
        recs = (
            records
            if records is not None
            else [
                {
                    "type": "user",
                    "uuid": f"{sid[:8]}-u1",
                    "sessionId": sid,
                    "cwd": str(folder),
                    "origin": {"kind": "human"},
                    "message": {"content": "hello"},
                },
                {"type": "agent-name", "agentName": f"name-{sid[:4]}", "sessionId": sid},
            ]
        )
        t.write_text("".join(json.dumps(r) + "\n" for r in recs))
        return t

    def staff_file(self, sid: str, name: str, folders: dict[str, str], extra: str = "") -> Path:
        f = self.config / "staff.d" / f"{sid}.yaml"
        f.write_text(
            "\n".join([f'name: "{name}"', "folder:", *(f"  {h}: {p}" for h, p in folders.items())])
            + "\ndescription: test staffer\n"
            + extra
        )
        return f

    def trust(self, text: str) -> None:
        """trust.yaml as given, in the current layout unless the text names its version."""
        (self.config / "trust.yaml").write_text(
            text if text.startswith("version:") else f"version: {layouts.TRUST.version}\n{text}"
        )

    def this_machine(self, scopes: dict[str, str] | None = None) -> None:
        """trust.yaml describing this machine, and the sessions given a scope."""
        sessions = "".join(f"  {sid}:\n    scope: {sc}\n" for sid, sc in (scopes or {}).items())
        self.trust(
            f"machines:\n  {HERE}:\n    home: {self.home}\n    machine_id: {portable.machine_id()}\n"
            + (f"sessions:\n{sessions}" if sessions else "")
        )

    def keys(self, window: str, *keys: str) -> None:
        """Press keys in a window of the test's tmux server, as someone at it would."""
        subprocess.run(["tmux", "-L", self.tmux.socket, "send-keys", "-t", window, *keys], check=True)

    def manager(self, sid: str, name: str, folder: Path) -> Caller:
        """A manager as it calls: its staff file in `folder`, where its session is filed (with a transcript
        of the test's, or a plain one); `acting` gives it its scope."""
        if not list(self.projects.glob(f"*/{sid}.jsonl")):
            self.transcript(sid, folder)
        self.staff_file(sid, name, {HERE: str(folder)})
        return Caller(Kind.FOLDER, sid, name, folder=folder)

    def fake_proc(self, chain: list[tuple[int, int, str, str]]) -> Path:
        """A /proc holding (pid, ppid, comm, exe) for each process, from the caller upwards."""
        root = self.home / "proc"
        for pid, ppid, comm, exe in chain:
            d = root / str(pid)
            d.mkdir(parents=True)
            (d / "stat").write_text(f"{pid} ({comm}) S {ppid} " + " ".join(["0"] * 17) + f" {1000 + pid} 0\n")
            (d / "comm").write_text(comm + "\n")
            (d / "exe").symlink_to(exe)
        return root

    # --- who is calling -----------------------------------------------------------------------

    def origin(self, fs: ClaudeFS) -> Origin:
        """Where a call by `self.caller` comes from. The user is at a terminal with no Claude process above; the
        login unit is its own invocation. A session is a Claude process that Claude Code registered: this very
        test process stands in for it, with a session file naming the session, as one mid-turn has. Who that
        makes the caller (its scope, its folder) is then claudestra's to work out from the fixture's config."""
        mine = self.home / ".claude" / "sessions" / f"{os.getpid()}.json"
        mine.unlink(missing_ok=True)
        who = self.caller
        if who.kind == Kind.HUMAN:
            return Origin(terminal=True)
        if who.kind == Kind.LOGIN:
            return Origin(login_unit=True)
        ppid, start = portable.proc_stat(PROC, os.getpid())
        record = {
            "pid": os.getpid(),
            "sessionId": who.session,
            "cwd": str(who.folder or self.home),
            "procStart": start,
            "kind": "interactive",
            "status": "busy",
            "name": who.name,
        }
        mine.parent.mkdir(exist_ok=True)
        mine.write_text(json.dumps(record))
        me = proctree.read_proc(fs, os.getpid())
        return Origin([me], proctree.claudes(fs, [me]))

    # --- the context --------------------------------------------------------------------------

    def context(
        self, *, machine: Machine | None = None, proc: Path | None = None, parent: int | None = None
    ) -> Context:
        """A context on this world as it is now, made the current one; `proc` and `parent` are this call's, in
        place of the home's."""
        fs = ClaudeFS(self.home, proc=proc or self.proc)
        parent = parent or self.parent
        c = Context(
            fs=fs,
            machine=machine or Machine.here(self.home),
            paths=self.paths,
            origin=self.origin(fs) if parent is None else Origin.read(fs, parent),
            tmux=self.tmux,
            transport=self.transport,
            clock=self.clock,
            lock=self.lock,
            claude=self.claude,
            overridden=self.overridden,
        )
        self._active.close()
        self._active.enter_context(c.active())
        self.cli.context = c
        return c

    def acting(self, caller: Caller, scopes: dict[str, str] | None = None) -> Context:
        """A context called by `caller`. This machine is described in trust.yaml, with `scopes`, when scopes are
        given or the test has written no trust.yaml of its own, and a calling session has the scope its kind
        says, a device scope with a staff file in the home folder if the test wrote it none. The rest of what
        makes a session that caller (a manager's staff file and transcript, in its folder) is the test's to lay
        out, and claudestra must find the caller the test named."""
        file = self.config / "trust.yaml"
        if scopes is not None or not file.exists():
            self.this_machine(scopes)
        if caller.kind == Kind.DEVICE and not (self.config / "staff.d" / f"{caller.session}.yaml").exists():
            self.staff_file(caller.session, caller.name or "device", {HERE: str(self.home)})  # a scope is a staffer's
        scoped = caller.kind in (Kind.DEVICE, Kind.FOLDER)
        if scoped and config.load(HERE, self.home, self.config).scope(caller.session) != caller.kind:
            config.TRUST.change(file, trust_file.set_scope(caller.session, Scope(caller.kind)))
        self.caller = caller
        c = self.context()
        if caller.session:
            found = c.subject
            assert (found.kind, found.session, found.folder) == (caller.kind, caller.session, caller.folder), (
                found.note or found.describe()
            )
        return c

    def files(self, machine_id: str | None = None, parent: int | None = None) -> Context:
        """For a test of the files alone: a context on a machine named HOST, reading the fixture /proc, where only
        what the test put there runs."""
        return self.context(machine=Machine(HOST, machine_id, self.home), proc=self.home / "proc", parent=parent)

    def setup(self) -> tuple[ClaudeFS, Trust, Model]:
        c = self.files()
        return c.fs, c.trust, c.model


def doctor(c: Context, names: list[str] | None = None, deep: bool = False) -> list[checks.Result]:
    """The named doctor checks, or every one, on what the context holds."""
    return checks.run(checks.CheckInput(c.fs, c.trust, c.machine, c.chain, c.paths.unit, deep), names)


def aged(p: Path, seconds: int = 3600) -> Path:
    """Make a file look untouched for a while, past the recent-write guard."""
    st = p.stat()
    os.utime(p, (st.st_atime - seconds, st.st_mtime - seconds))
    return p


def far_side(
    tmp_path: Path, ssh: str | None = "stand-in", machine_id: str | None = None
) -> tuple[LocalTransport, dict[str, MachineConf], Path]:
    """A second home standing in for the other machine. The helper reports this machine's real hostname
    and derived ID, so the stand-in takes them, unless `machine_id` says otherwise."""
    far_home = tmp_path / "far"
    (far_home / ".claude" / "projects").mkdir(parents=True)
    name = socket.gethostname()
    conf = MachineConf(name, Path("/"), ssh, machine_id or portable.machine_id(), [])
    return LocalTransport(name, far_home), {name.lower(): conf}, far_home


@pytest.fixture(autouse=True)
def home(tmp_path: Path) -> Iterator[Home]:
    """Every test's world. No test has a context but the ones it builds, so none reaches the user's files."""
    h = Home(tmp_path)
    Home.current = h
    with h.cli.active():
        yield h
    h.close()
    h.prompter.settled()


@pytest.fixture
def server(home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """A stand-in for claude, which the home's sessions start: it records its arguments and its environment in
    the test's folder, then waits, and exits on Ctrl-C as Claude Code does. It registers no session file, so a
    start waits as long as it ever does, which is cut short here."""
    fake = tmp_path / "claude"
    fake.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp_path}/argv\nenv > {tmp_path}/env\n'
        'trap "exit 0" INT\nwhile :; do sleep 1; done\n'
    )
    fake.chmod(0o755)
    monkeypatch.setattr(runner, "STARTUP_WAIT", 1.0)
    home.claude = str(fake)
    return tmp_path, str(fake)


def argv(tmp: Path) -> list[str]:
    """What the stand-in was started with, once it has said."""
    Home.current.clock.wait_until((tmp / "env").exists, 50)
    return (tmp / "argv").read_text().splitlines()


@pytest.fixture(autouse=True, scope="session")
def no_real_tmux() -> Iterator[None]:
    """tmux itself keeps every test off the user's server: its sockets go in a folder made for this run, and the
    server the tests may be running inside is forgotten, so even a command given no socket finds no session of
    the user's. The folder goes with the run, so no dead socket of a test server is left in the user's own."""
    with pytest.MonkeyPatch.context() as patch, tempfile.TemporaryDirectory(prefix="clost-") as folder:
        patch.setenv("TMUX_TMPDIR", folder)
        patch.delenv("TMUX", raising=False)
        yield
        for sock in Path(folder).glob("tmux-*/*"):
            subprocess.run(["tmux", "-S", str(sock), "kill-server"], capture_output=True)


@pytest.fixture(autouse=True)
def no_real_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The XDG folders and ZDOTDIR are the fixture home's defaults, whatever the user's environment sets, so
    shell completion never reaches the user's own."""
    home = tmp_path / "home"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.delenv("ZDOTDIR", raising=False)


@pytest.fixture
def outside_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """The environment of a shell no Claude session started, for a test that identifies its caller as claudestra
    does; the tests themselves may be run from a session."""
    for name in SESSION_ENV:
        monkeypatch.delenv(name, raising=False)


# --- the command line, as the CLI tests drive it -------------------------------------------------


def run(app, args, **kwargs):
    """One command, as one process would run it: with a context of its own, made from the test's world as it is
    when the command runs."""
    home = Home.current
    return CliRunner().invoke(app, args, obj=Given(home.context(), home.prompter), **kwargs)


@pytest.fixture
def at_terminal(home: Home) -> Scripted:
    """A person at a terminal, who answers as the test says."""
    home.prompter.terminal = True
    return home.prompter


@pytest.fixture
def as_the_user(home: Home) -> None:
    """This machine described in the fixture's trust.yaml, and the caller the user at a terminal."""
    home.this_machine()
    home.caller = HUMAN


@pytest.fixture(autouse=True)
def no_update_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """No test asks a real repository for its tags."""
    monkeypatch.setattr(updates, "latest", lambda timeout=5: None)
    monkeypatch.setattr(updates, "refresh_later", lambda cache_dir: None)


@pytest.fixture(autouse=True)
def no_real_claude_version(monkeypatch: pytest.MonkeyPatch):
    """No test asks the machine's own claude its version, which a CI runner lacks: what PATH would give is unknown,
    so nothing reads as outdated unless a test names the claude to compare with."""
    from claudestra.ops import claude_version

    monkeypatch.setattr(claude_version, "current", lambda exe=None: claude_version.of(exe) if exe else None)


class _NoSystemctl:
    """subprocess for ops/unit.py in tests: records what would have run, and runs nothing. Asked whether the unit
    is enabled, it answers from what was run."""

    def __init__(self):
        self.ran: list[list[str]] = []
        self.enabled = False

    def run(self, argv, **kw):
        import subprocess

        if "is-enabled" in argv:
            return subprocess.CompletedProcess(argv, 0 if self.enabled else 1, "", "")
        self.ran.append(list(argv))
        self.enabled = "enable" in argv or (self.enabled and "disable" not in argv)
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.fixture(autouse=True)
def no_real_login_unit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """No test runs systemctl; the unit's file is the fixture home's (`Home.paths`)."""
    # Nor does the unit depend on a claude being on this machine's PATH, which a CI runner lacks.
    monkeypatch.setattr(unit, "claude_path", lambda: "/usr/bin/claude")
    fake = _NoSystemctl()
    monkeypatch.setattr(unit, "subprocess", fake)
    return fake


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--write-golden", action="store_true", help="Write tests/golden/ again from what the commands print now."
    )
