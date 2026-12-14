"""The tmux runner (docs/architecture.md §7): one tmux session, one window per staffer, named
by its session ID.

`remain-on-exit` is set before the staffer starts, so one that exits at once leaves its window and
status behind; the window cannot be renamed; the desktop variables reach it for graphical pinentry,
and a PATH holding claude and claudestra; and no Claude Code variable reaches it, so it is not taken for a
child of whoever ran claudestra.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from .. import portable
from ..caller import filed_under, transcript_problem
from ..claude_fs import BUSY, ClaudeFS
from ..clock import Clock
from ..errors import Refused
from . import (
    TMUX_SESSION,
    Cleared,
    Exited,
    Launch,
    NotHere,
    Running,
    Started,
    StartPlan,
    Stopped,
    StopPlan,
    StopResult,
    Unconfirmed,
    WouldClear,
    WouldStart,
    WouldStop,
)

DESKTOP_VARS = ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_SESSION_TYPE")
HOLD = "sleep 2147483647"  # a window's placeholder until its options are set
STARTUP_WAIT = 20.0  # seconds to wait for Claude Code to write the new run's session file
RENAME_WAIT = 10.0  # seconds to wait for a typed /rename to reach custom-title.json
INTERRUPT_WAIT = 0.5  # seconds between the two Ctrl-Cs that end Claude Code, and after them
STOP_WAIT = 15.0  # seconds to wait for a session to exit after them
TERM_WAIT = 3.0  # seconds to wait for it to exit after SIGTERM
ANSI = re.compile(r"\x1b\[[0-9;]*m")
DIM = "\x1b[2m"
LEAD = re.compile(r"^(?:[ \xa0]|\x1b\[(?!2m)[0-9;]*m)*")  # spaces, and any styling but dim
OPTION = "@claudestra_session"  # the window option holding its session's ID; its name is the session's name
WINDOW_OPTIONS = (("remain-on-exit", "on"), ("automatic-rename", "off"), ("allow-rename", "off"))


@dataclass
class Window:
    id: str
    name: str  # what tmux shows: the session's name
    dead: bool
    status: str
    pid: int | None
    session: str = ""  # its session's ID, from the window option


class Tmux:
    """The tmux server claudestra keeps its sessions in, and everything claudestra does to it. tmux is driven by
    its command line: what claudestra needs of it (a window respawned with its environment, one listing that
    carries a window option and an exit status, targets matched exactly) is what that offers directly.

    `socket` names a server other than the user's default one."""

    def __init__(self, socket: str | None, clock: Clock):
        self.session = TMUX_SESSION
        self.socket = socket
        self.clock = clock

    @property
    def _argv(self) -> list[str]:
        return ["tmux", *(["-L", self.socket] if self.socket else [])]

    def _tmux(self, *args: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run([*self._argv, *args], capture_output=True, text=True)
        except FileNotFoundError:
            raise Refused("tmux is not on PATH") from None

    def _run(self, *args: str) -> list[str]:
        """A tmux command's output, line by line; refused with what tmux said if it complained."""
        r = self._tmux(*args)
        if r.stderr.strip():
            raise Refused(f"tmux {' '.join(args[:2])}: {' '.join(r.stderr.split())}")
        return r.stdout.rstrip("\n").split("\n") if r.stdout.strip("\n") else []

    # --- what is there ------------------------------------------------------------------------

    def exists(self) -> bool:
        """Whether claudestra's tmux session exists on the server."""
        return self._tmux("has-session", "-t", f"={self.session}").returncode == 0

    def windows(self) -> list[Window]:
        if not self.exists():
            return []
        fmt = "#{window_id}\t#{pane_dead}\t#{pane_dead_status}\t#{pane_pid}\t#{" + OPTION + "}\t#{window_name}"
        out = []
        for line in self._run("list-windows", "-t", f"={self.session}", "-F", fmt):
            wid, dead, status, pid, sid, name = line.split("\t", 5)
            out.append(Window(wid, name, dead == "1", status, int(pid) if pid.isdigit() else None, sid))
        return out

    def window(self, session_id: str) -> Window | None:
        """A session's window, found by the session ID it holds, which a rename does not change.

        Matched here exactly: tmux would read a target as a pattern."""
        return next((w for w in self.windows() if w.session == session_id), None)

    def alive(self, session_id: str) -> Window | None:
        """The session's window where the process in it is alive, whether or not Claude Code has written its
        session file yet; none where it has no window, or there is no tmux on this machine at all."""
        if shutil.which("tmux") is None:
            return None
        w = self.window(session_id)
        return w if w is not None and not w.dead else None

    def screen(self, wid: str, lines: int) -> list[str]:
        """The window's last `lines` lines of screen and scrollback, as plain text, trailing blank lines dropped."""
        rows = self._run("capture-pane", "-p", "-J", "-S", f"-{lines}", "-t", wid)
        while rows and not rows[-1].strip():
            rows.pop()
        return rows[-lines:]

    def unsent(self, wid: str) -> str:
        """Text typed into Claude Code's prompt in the window and not sent, or "" when there is none.

        The prompt is the last line beginning with ❯, and runs to the rule drawn under it. Claude Code
        shows a suggestion there dimmed; typing replaces it, so it does not count as text.
        """
        rows = self._run("capture-pane", "-e", "-p", "-t", wid)
        plain = [ANSI.sub("", r) for r in rows]
        at = next((i for i in range(len(plain) - 1, -1, -1) if plain[i].lstrip().startswith("❯")), None)
        if at is None:
            raise Refused("no Claude Code prompt is showing in its window; look at it with `claudestra session attach`")
        rest = LEAD.sub("", rows[at].split("❯", 1)[1])
        typed = [] if rest.startswith(DIM) or not ANSI.sub("", rest).strip() else [ANSI.sub("", rest).strip()]
        for line in plain[at + 1 :]:
            if line.lstrip().startswith("─"):
                break
            if line.strip():
                typed.append(line.strip())
        return "\n".join(typed)

    def claude_vars(self) -> list[str]:
        """Claude Code's variables in the server's global environment, once there is a server."""
        lines = self._tmux("show-environment", "-g").stdout.splitlines() if self.exists() else []
        return [n for line in lines if (n := line.split("=", 1)[0].lstrip("-")).startswith("CLAUDE")]

    # --- what claudestra does to it -----------------------------------------------------------

    def open_window(self, session_id: str, folder: Path) -> str:
        """A window for the session, in claudestra's tmux session (made if there is none), holding a placeholder
        until `respawn` runs something in it; its ID. It is found by the session's ID from here on, keeps what
        it ran once that has exited, and cannot rename itself."""
        made = ["-d", "-P", "-F", "#{window_id}", "-n", session_id, "-c", str(folder), HOLD]
        if self.exists():
            wid = self._run("new-window", "-t", f"={self.session}:", *made)[0]
        else:
            wid = self._run("new-session", "-s", self.session, *made)[0]
        self.hold(wid, session_id)
        return wid

    def hold(self, wid: str, session_id: str) -> None:
        """Mark the window as the session's, and set it to keep what it ran and its name."""
        for option, value in WINDOW_OPTIONS:
            self._run("set-option", "-w", "-t", wid, option, value)
        self._run("set-option", "-w", "-t", wid, OPTION, session_id)

    def name_window(self, wid: str, name: str) -> None:
        """Show the session's name on its window; the ID it is found by stays in its option."""
        self._run("rename-window", "-t", wid, name)

    def respawn(self, wid: str, folder: Path, env: dict[str, str], command: str) -> None:
        """Run `command` in the window, in `folder`, with `env` added to its environment, in place of what it holds."""
        variables = [x for k, v in env.items() for x in ("-e", f"{k}={v}")]
        self._run("respawn-window", "-k", "-t", wid, "-c", str(folder), *variables, command)

    def interrupt(self, wid: str) -> None:
        """Press Ctrl-C in the window."""
        self._run("send-keys", "-t", wid, "C-c")

    def type(self, wid: str, text: str) -> None:
        """Type `text` into the window as it is, and press Enter."""
        self._run("send-keys", "-t", wid, "-l", text)
        self._run("send-keys", "-t", wid, "Enter")

    def kill_window(self, wid: str) -> None:
        self._run("kill-window", "-t", wid)

    def kill_server(self) -> None:
        """End the server and everything in it."""
        self._tmux("kill-server")

    def attach(self, wid: str | None) -> NoReturn:
        """Replace this process with a tmux client on claudestra's session, at the window if one is given."""
        env = dict(os.environ)
        here = os.environ.get("TMUX", "").split(",")[0]
        same_server = bool(here) and os.path.basename(here) == (self.socket or "default")
        if here and not same_server:
            env.pop("TMUX", None)  # inside another tmux server: nest, which tmux allows once told
        target = f"={self.session}"
        argv = self._argv
        if not wid:
            argv += ["switch-client" if same_server else "attach-session", "-t", target]
        else:
            # A session of its own, grouped with claudestra's, so that going to this window moves no one else who
            # is attached. It is destroyed once unattached, which tmux would do at once to one not yet attached,
            # so that is set after the client is on it.
            view = f"{self.session}-view-{os.getpid()}"
            if same_server:
                argv += ["new-session", "-d", "-t", target, "-s", view, ";", "select-window", "-t", f"{view}:{wid}"]
                argv += [";", "switch-client", "-t", view, ";", "set-option", "-t", view, "destroy-unattached", "on"]
            else:
                argv += ["new-session", "-t", target, "-s", view, ";", "set-option", "destroy-unattached", "on"]
                argv += [";", "select-window", "-t", f"{view}:{wid}"]
        os.execvpe("tmux", argv, env)


def launch_path(claude: str) -> str:
    """PATH for a session claudestra starts: the folders holding claude and claudestra first, then claudestra's own PATH.

    The login unit runs under the systemd user manager's PATH, which need not hold either, and a
    staffer calls both."""
    claudestra = shutil.which("claudestra") or (
        sys.argv[0] if os.path.basename(sys.argv[0]) in ("claudestra", "clost") else None
    )
    first = [str(Path(x).absolute().parent) for x in (claude, claudestra) if x]
    rest = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]
    return os.pathsep.join(dict.fromkeys(first + rest))


def drop_claude_env() -> None:
    """Remove Claude Code's variables from this process, so a tmux server it starts lacks them too."""
    for k in [k for k in os.environ if k.startswith("CLAUDE")]:
        del os.environ[k]


def plan_start(fs: ClaudeFS, host: str, t: Tmux, launch: Launch, claude: str | None) -> StartPlan:
    """What starting the session would run, refusing what cannot be started; nothing, for one that runs in its
    window already. Who may is the action's to decide (actions/session_start.py)."""
    w = t.window(launch.session)
    if w and not w.dead:
        return Running(launch.name)
    if pid := portable.running_pid(fs.sessions, fs.proc, launch.session):
        raise Refused(
            f"{launch.name!r} is already running outside claudestra's tmux (pid {pid}); resuming it would fork it"
        )
    if launch.new:
        if filed_under(fs, launch.session):
            raise Refused(f"session {launch.session} exists already")
    elif why := transcript_problem(fs, host, launch.session, launch.folder):
        raise Refused(why)
    if not launch.folder.is_dir():
        raise Refused(f"{launch.folder} does not exist")
    if claude is None:
        raise Refused("claude is not on PATH; give its path with --claude")
    if not Path(claude).is_file():
        raise Refused(
            f"claude is not at {claude}; if the login unit named that path, reinstall it with `claudestra install login-unit`"
        )
    if launch.new:
        argv = [claude, "--session-id", launch.session, "--name", launch.name, "--remote-control", launch.name]
        argv += launch.settings.options()
        argv += [launch.prompt] if launch.prompt else []
    else:
        argv = [claude, "--resume", launch.session, "--remote-control", launch.name]
        argv += launch.settings.options()
    return WouldStart(launch.name, launch.folder, tuple(argv))


def launch(t: Tmux, how: Launch, would: WouldStart) -> None:
    """Run the session as planned, in a window of its own, named by its session ID: resumed, or begun if it is
    new. Whether it came up is `started`'s to say."""
    env = {v: os.environ[v] for v in DESKTOP_VARS if os.environ.get(v)}
    drop_claude_env()
    if w := t.window(how.session):  # the window an earlier run of it exited in
        wid = w.id
        t.hold(wid, how.session)
    else:
        wid = t.open_window(how.session, how.folder)
    t.name_window(wid, how.name)
    # Asked of the server only now that it exists: one started earlier, by anyone, may hold them.
    # PATH goes on env's command line: the shell tmux runs the command in, and tmux itself, would
    # otherwise put back their own.
    path = f"PATH={launch_path(would.argv[0])}"
    command = shlex.join(["env", *(x for n in sorted(set(t.claude_vars())) for x in ("-u", n)), path, *would.argv])
    t.respawn(wid, how.folder, env, command)


def started(fs: ClaudeFS, t: Tmux, launch: Launch) -> Started | Exited | Unconfirmed:
    """How a session just launched came up, waiting for Claude Code to write its session file: it runs, it
    exited at once, or neither is known once the wait is over."""

    def outcome() -> Started | Exited | None:
        if pid := portable.running_pid(fs.sessions, fs.proc, launch.session):
            return Started(launch.name, pid)
        if (now := t.window(launch.session)) and now.dead:
            return Exited(launch.name, now.status)
        return None

    return t.clock.wait_until(outcome, STARTUP_WAIT) or Unconfirmed(launch.name, STARTUP_WAIT)


def plan_stop(fs: ClaudeFS, t: Tmux, sid: str, name: str, force: bool) -> StopPlan:
    """What stopping the session would do to its window, refusing one in the middle of a turn unless forced. Who
    may is the action's to decide."""
    w = t.window(sid)
    if not w:
        return NotHere(name, portable.running_pid(fs.sessions, fs.proc, sid))
    if w.dead:
        return WouldClear(name, w.status)
    pf = fs.live_pid_file(w.pid) if w.pid else None
    if pf and pf.get("status") == BUSY and not force:
        raise Refused(f"{name!r} is in the middle of a turn; wait, or pass --force")
    return WouldStop(name, w.pid)


def stop(t: Tmux, sid: str, would: StopPlan) -> StopResult:
    """Stop the session's window as planned: two Ctrl-Cs, then SIGTERM; or clear away the window of one that had
    exited. One with no window is left as it is."""
    w = t.window(sid)
    if isinstance(would, NotHere) or w is None:
        return would if isinstance(would, NotHere) else Stopped(would.name)
    name = would.name
    if isinstance(would, WouldClear):
        t.kill_window(w.id)
        return Cleared(name, would.status)

    def gone() -> bool:
        now = t.window(sid)
        return now is None or now.dead

    # Claude Code exits on a second Ctrl-C; the conversation is kept and can be resumed.
    for _ in range(2):
        t.interrupt(w.id)
        t.clock.sleep(INTERRUPT_WAIT)
    t.clock.wait_until(gone, STOP_WAIT, poll=0.5)
    now = t.window(sid)
    if now and not now.dead and now.pid:
        with contextlib.suppress(ProcessLookupError):
            os.kill(now.pid, signal.SIGTERM)
        t.clock.wait_until(gone, TERM_WAIT, poll=0.5)
        now = t.window(sid)
    if now and not now.dead:
        raise Refused(f"{name!r} (pid {now.pid}) did not exit; its window is left as it was")
    if now:
        t.kill_window(now.id)
    return Stopped(name)


def running_window(fs: ClaudeFS, t: Tmux, session_id: str) -> tuple[int | None, Window | None]:
    """The session's live pid, and the window in claudestra's tmux it runs in, matched by pid, not name."""
    pid = portable.running_pid(fs.sessions, fs.proc, session_id)
    return pid, next((w for w in t.windows() if pid and not w.dead and w.pid == pid), None)


def ready(fs: ClaudeFS, t: Tmux, w: Window, sid: str) -> None:
    """Refuse a window whose session is mid-turn, or whose prompt holds unsent text."""
    pf = fs.live_pid_file(w.pid) if w.pid else None
    if pf and pf.get("status") == BUSY:
        raise Refused(f"{sid} is in the middle of a turn; wait for it to finish")
    if typed := t.unsent(w.id):
        raise Refused(f"{sid}'s prompt holds unsent text ({typed[:60]!r}); send or clear it first")


def check_text(text: str) -> str:
    if not text.strip() or "\n" in text or "\r" in text:
        raise Refused("the text is one line, not empty: Enter sends it")
    return text


def window_to_type_into(fs: ClaudeFS, t: Tmux, sid: str) -> Window:
    """The window of a session running in claudestra's tmux, idle, with nothing typed in it."""
    pid, w = running_window(fs, t, sid)
    if not w:
        raise Refused(
            f"{sid} is not running in claudestra's tmux" + (f" (it runs as pid {pid} elsewhere)" if pid else "")
        )
    ready(fs, t, w, sid)
    return w


def type_into(fs: ClaudeFS, t: Tmux, sid: str, w: Window, text: str) -> None:
    """Type one line into the window and press Enter, checking again first, since time has passed."""
    if running_window(fs, t, sid)[1] != w:
        raise Refused(f"{sid} is no longer running in window {w.id}; run it again")
    ready(fs, t, w, sid)
    t.type(w.id, check_text(text))


def rename_in_window(fs: ClaudeFS, t: Tmux, sid: str, title: Path, w: Window, name: str) -> None:
    """Type /rename into the window and wait until custom-title.json carries the new name."""
    type_into(fs, t, sid, w, f"/rename {name}")

    def taken() -> bool:
        with contextlib.suppress(OSError, ValueError):
            return json.loads(title.read_text()).get("customTitle") == name
        return False

    if t.clock.wait_until(taken, RENAME_WAIT):
        t.name_window(w.id, name)
        return
    raise Refused(
        f"typed /rename into {w.id}, but it had not taken after {RENAME_WAIT:g}s; look with `claudestra session attach`"
    )
