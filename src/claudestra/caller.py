"""Who is calling claudestra, and what it may do (docs/design.md §4, docs/architecture.md §6.4).

A guard against a session acting by mistake, not security: every session runs as the same user.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .claude_fs import ClaudeFS, PidFile
from .errors import Refused
from .portable import UNIT
from .proctree import ClaudeProc, Proc, chain, claudes
from .trust import Trust
from .vocabulary import Kind


def login_invocation() -> str | None:
    """The current invocation ID of claudestra's login unit, or None if it has none."""
    try:
        r = subprocess.run(
            ["systemctl", "--user", "show", UNIT, "-p", "InvocationID", "--value"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    v = r.stdout.strip()
    return v if r.returncode == 0 and v else None


def in_login_unit(proc: Path) -> bool:
    """Whether this process runs in the login unit's own cgroup. An INVOCATION_ID can be set by
    anyone starting a process (`systemd-run -E`); the cgroup a unit's processes run in cannot."""
    try:
        lines = (proc / "self" / "cgroup").read_text().splitlines()
    except OSError:
        return False
    return any(line.rstrip().endswith(f"/{UNIT}") for line in lines)


# What Claude Code sets in the environment of everything a session runs (docs/architecture.md §3). A variable that
# only starts with CLAUDE proves nothing: the user's own shell may set CLAUDE_CONFIG_DIR, or claudestra's
# CLAUDESTRA_CONFIG.
SESSION_ENV = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID")


@dataclass(frozen=True)
class Origin:
    """Where this process was called from: its process chain, read once, and what else decides who the caller
    is when no Claude process is in it. Everything that asks who is calling, or whether a Claude session may
    be, reads the one Origin the context holds."""

    procs: list[Proc] = field(default_factory=list)  # the parent process and every ancestor, nearest first
    claudes: list[ClaudeProc] = field(default_factory=list)  # the Claude processes among them, nearest first
    session_env: bool = False  # Claude Code's variables are in the environment
    login_unit: bool = False  # this is the current invocation of claudestra's login unit
    terminal: bool = False  # standard input is a terminal

    @classmethod
    def read(cls, fs: ClaudeFS, parent: int) -> Origin:
        """The origin of a process whose parent is `parent`, in this process's environment."""
        procs = chain(fs, parent)
        found = claudes(fs, procs)
        session_env = any(name in os.environ for name in SESSION_ENV)
        # claudestra's login unit: only the current invocation of that very unit. Asked of systemd only where
        # it would decide the caller.
        inv = os.environ.get("INVOCATION_ID")
        login = not found and not session_env and bool(inv) and in_login_unit(fs.proc) and inv == login_invocation()
        return cls(procs, found, session_env, login, sys.stdin.isatty())


@dataclass
class Caller:
    kind: Kind
    session: str | None = None
    name: str | None = None
    pid: int | None = None
    folder: Path | None = None  # a folder-scope caller's validated folder
    note: str = ""  # why a folder-scope caller has no folder

    def describe(self) -> str:
        if self.kind == Kind.HUMAN:
            return "the user, at a terminal"
        if self.kind == Kind.LOGIN:
            return f"claudestra's login unit ({UNIT})"
        if self.kind == Kind.UNSCOPED:
            return f"session {self.name!r} ({self.session}, pid {self.pid}, no scope)"
        return f"{self.kind}-scope {self.name!r} ({self.session}, pid {self.pid})"


def filed_under(fs: ClaudeFS, sid: str) -> list[str]:
    """The slugs holding the session's transcript on this machine."""
    return [p.parent.name for p in fs.projects.glob(f"*/{sid}.jsonl")]


def transcript_problem(fs: ClaudeFS, host: str, sid: str, folder: Path | None) -> str | None:
    """Why `folder` is not where the session is filed, if it is not: for a staffer, the folder its staff
    file gives.

    It must be the folder its session is filed under, redirects followed, since resuming from any
    other folder forks the session (docs/architecture.md §6.2); and, where the transcript records the folder
    the session started in, that very folder, since different folders can share a slug.
    """
    found = filed_under(fs, sid)
    if not found:
        return f"session {sid} has no transcript on {host}"
    if len(found) > 1:
        return f"session {sid} is filed under {len(found)} slugs on {host}: {', '.join(found)}"
    if not folder or fs.filed_slug(folder) != found[0]:
        return f"session {sid} is filed under {found[0]} on {host}, not under {folder}; its staff file is out of date"
    first = fs.first_cwd(fs.transcript(found[0], sid))
    if first and fs.filed_slug(first) == found[0] and Path(os.path.normpath(first)) != folder:
        return f"session {sid} started in {first}, which shares a slug with {folder}; its staff file names the wrong folder"
    return None


def validated_folder(fs: ClaudeFS, host: str, trust: Trust, pf: PidFile) -> tuple[Path | None, str]:
    """A folder-scope session's folder: its staff file's, if the slug and its process agree."""
    me = trust.staff_file(pf.session_id)
    if me is None or me.folder is None:
        return None, f"no staff file gives its folder on {host}"
    if why := transcript_problem(fs, host, me.session, me.folder):
        return None, why
    # The slug maps several folders to one name, so the folder must also be the one Claude Code
    # recorded the process as running in.
    cwd = pf.get("cwd")
    if not isinstance(cwd, str) or Path(os.path.normpath(cwd)) != me.folder:
        return None, f"its staff file names {me.folder}, but the session runs in {cwd}"
    return me.folder, ""


def identify(fs: ClaudeFS, host: str, trust: Trust, origin: Origin) -> Caller:
    """The caller, from the Claude processes in its process chain (proctree.py).

    The nearest Claude process is the caller, and its session must be one Claude Code registered for
    it; a Claude process with no session file (a headless or child run, or an unknown format) is
    refused rather than guessed at. With no Claude process in the chain, the caller is the user only at
    a terminal and without a Claude session's environment.
    """
    if origin.claudes:
        nearest = origin.claudes[0]
        pf = nearest.pid_file
        if pf is None or not pf.session_id:
            raise Refused(
                f"called from a Claude process (pid {nearest.proc.pid}, {nearest.proc.exe or nearest.proc.comm}) with no session file; claudestra cannot tell which session it is"
            )
        sid = pf.session_id
        kind = Kind.of_scope(trust.scope(sid))
        name = pf.get("name")
        caller = Caller(kind, sid, name if isinstance(name, str) else None, pf.pid)
        if kind == Kind.FOLDER:
            caller.folder, caller.note = validated_folder(fs, host, trust, pf)
        return caller
    if origin.session_env:
        raise Refused("called with a Claude session's environment but no Claude process above it in the process tree")
    if origin.login_unit:  # it may only start this machine's managers
        return Caller(Kind.LOGIN)
    if not origin.terminal:
        raise Refused("not called from a terminal or from a known Claude session")
    return Caller(Kind.HUMAN)
