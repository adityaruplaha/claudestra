"""The context: one per process, holding what every action reads (docs/architecture.md §4).

It is where the process's collaborators are made and kept: Claude Code's files, this machine, the trust config,
the folders claudestra keeps its own files in, the tmux server, the other machine's transport, the clock, the
`claude` to run, and where the call came from, which gives the subject: who is calling, as the process chain
shows it. Everything else reaches them through `Context.current()`, so nothing passes these around.
`Context.production` makes the real ones; a context built by keyword holds whatever it is given. The model is
read from disk when asked and read again with `refresh()`, since Claude Code changes those files underneath
any copy.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import ClassVar

from .caller import Caller, Origin, identify
from .claude_fs import ClaudeFS
from .clock import Clock
from .config import load
from .errors import Refused
from .model import Machine, Model, build
from .paths import CONFIG_ENV, Paths
from .proctree import ClaudeProc
from .runners.tmux import Tmux
from .schema import CLAUDE_DEFAULTS, LaunchSettings
from .transport import SSHTransport, Transport
from .trust import MachineConf, Trust, tilde
from .vocabulary import Scope


class Context:
    _current: ClassVar[Context | None] = None

    def __init__(
        self,
        *,
        fs: ClaudeFS,
        machine: Machine,
        paths: Paths,
        origin: Origin,
        tmux: Tmux,
        transport: Callable[[MachineConf], Transport],
        clock: Clock,
        claude: str | None,
        overridden: bool,
    ):
        self.fs = fs
        self.machine = machine
        self.paths = paths
        self.origin = origin  # where the call came from: read once, since the process chain does not change
        self.tmux = tmux
        self.transport = transport  # how another machine is reached, given its entry in trust.yaml
        self.clock = clock
        # The claude a session is started with: PATH's, unless the command names another (--claude). None where
        # PATH has none.
        self.claude = claude
        # Pointing claudestra at another home or config could hand a caller a scope it lacks, so either is
        # honoured for the user only (the preamble of every changing action).
        self.overridden = overridden
        self.trust: Trust = load(machine.hostname, fs.home, paths.config)
        self._model: Model | None = None
        self._subject: Caller | None = None

    @classmethod
    def production(cls, home: Path | None = None, config: Path | None = None) -> Context:
        """The context of a real run: this machine, its real collaborators, and this process's own origin. `home`
        and `config` are the user's to override."""
        fs = ClaudeFS(home)
        clock = Clock()
        return cls(
            fs=fs,
            machine=Machine.here(fs.home),
            paths=Paths.of(fs.home, config),
            origin=Origin.read(fs, os.getppid()),
            tmux=Tmux(None, clock),
            transport=SSHTransport,
            clock=clock,
            claude=shutil.which("claude"),
            overridden=home is not None or config is not None or CONFIG_ENV in os.environ,
        )

    @classmethod
    def current(cls) -> Context:
        if cls._current is None:
            raise RuntimeError("no claudestra context; the command line creates it")
        return cls._current

    @contextmanager
    def active(self) -> Iterator[Context]:
        """This context as the current one for the duration, the one before it put back after."""
        previous, Context._current = Context._current, self
        try:
            yield self
        finally:
            Context._current = previous

    # --- what it reads ------------------------------------------------------------------------

    @property
    def model(self) -> Model:
        if self._model is None:
            self._model = build(self.fs, self.trust, self.machine)
        return self._model

    def refresh(self) -> Model:
        """The config and the model read again: inside the lock before an action runs, and after it,
        since an action may have changed either (a rename changes a staff file's name). The subject is
        worked out again from them when next asked for."""
        self.trust = load(self.machine.hostname, self.fs.home, self.paths.config)
        self._model = None
        self._subject = None  # its scope and its folder are the config's to say
        return self.model

    @property
    def subject(self) -> Caller:
        """Who is calling, from the process chain, never from an argument (docs/architecture.md §6.4)."""
        if self._subject is None:
            self._subject = identify(self.fs, self.machine.hostname, self.trust, self.origin)
        return self._subject

    @property
    def chain(self) -> list[ClaudeProc]:
        """The Claude processes in the chain that called claudestra, nearest first, each with its session
        where a live session file names it. The nearest is the subject; the rest are those it runs under."""
        return self.origin.claudes

    RESTRICTED = (
        "restricted mode: a Claude process is in the chain that called claudestra, so a Claude session may be running it;"
        " what is the user's alone is refused"
    )

    @property
    def restricted(self) -> bool:
        """Whether claudestra runs under Claude: any Claude process in the chain, however far up.

        Then whatever is the user's alone is refused, whoever the subject is taken to be, since a Claude session may
        be driving the terminal. It is decided from the chain, never from the environment."""
        return bool(self.chain)

    def caller_line(self) -> str:
        """Who the nearest Claude process in the chain is, in one line: its session, its name on the staff,
        and its scope and where it applies. Read from the chain and the config alone, so it can
        be said even where identifying the subject would refuse."""
        if not self.chain:
            return "caller: no Claude process in the chain"
        near = self.chain[0]
        if near.session_id is None:
            return f"caller: a Claude process (pid {near.proc.pid}) with no session file, so no session can be named"
        sid, home = near.session_id, self.fs.home
        sf = self.trust.staff_file(sid)
        who = f"session {sid}" + (f" ({sf.name})" if sf else f" ({near.session_name})" if near.session_name else "")
        if sf is None:
            return f"caller: {who}, not on the staff, so no scope"
        scope = self.trust.scope(sid)
        if sf.folder is not None:
            where = f"over {tilde(sf.folder, home)}" if scope == Scope.FOLDER else "on this machine"
        else:
            where = "on " + ", ".join(sorted(sf.folders)) if sf.folders else "with no folder on any machine"
        return f"caller: {who}, " + (f"{scope} scope {where}" if scope else f"a specialist (no scope), {where}")

    # --- sessions -----------------------------------------------------------------------------

    def resolve(self, token: str) -> list:
        """Sessions matching a full ID, an 8+ character prefix, a bridge ID, a job's short ID, or a name."""
        from .session import Session

        return [Session(r.session_id) for r in self.model.resolve(token)]

    def session(self, ref: str):
        """Any session, by a full ID, an 8+ character prefix, a bridge ID, a job's short ID, its title,
        or a staffer's name. Always a plain Session, for callers that do not care whether it is on the
        staff; one that does asks `on_staff`, and one that needs a staffer calls `staffer` instead."""
        from .session import Session

        if (sf := self.trust.named(ref)) is not None or (sf := self.trust.staff_file(ref.strip().lower())) is not None:
            return Session(sf.session)  # a staffer whose session may be on another machine
        hits = self.resolve(ref)
        if not hits:
            raise Refused(f"no session matches {ref!r}")
        if len(hits) > 1:
            raise Refused(f"{ref!r} matches {len(hits)} sessions: " + ", ".join(f"{s.id} ({s.name})" for s in hits))
        return hits[0]

    def staffer(self, ref: str):
        """A staffer, by its name, its session's full ID or an 8+ character prefix of it, or anything
        `session` takes; refused if no staff file names it."""
        from .session import Staffer

        t = ref.strip()
        sf = self.trust.named(t) or next(
            (f for f in self.trust.staff if len(t) >= 8 and f.session.startswith(t.lower())), None
        )
        if sf is None:
            s = self.session(t)
            if (sf := self.trust.staff_file(s.id)) is None:
                raise Refused(f"{ref!r} is not on the staff")
        return Staffer(sf.session)

    def staff(self) -> list:
        """Every staffer, as the staff files list them."""
        from .session import Staffer

        return [Staffer(sf.session) for sf in self.trust.staff]

    def sessions(self) -> list:
        from .session import Session

        return [Session(sid) for sid in self.model.sessions]

    def name_of(self, session_id: str) -> str | None:
        """A session's name: its staff file's, or its title on this machine."""
        if (a := self.trust.staff_file(session_id)) is not None:
            return a.name
        r = self.model.sessions.get(session_id)
        return r.name if r else None

    # --- the actions whose object is not one session ----------------------------------------

    def restore(self, entry: str):
        from .actions.trash_restore import Restore

        return Restore(entry)

    def purge(self, choice):
        """`choice` is an ops.trash.Choice: the entries named, or the filters."""
        from .actions.trash_purge import Purge

        return Purge(choice)

    def fetch(
        self, session_id: str, host: str, src: str | None = None, dest: Path | None = None, copy_memory: bool = False
    ):
        from .actions.session_fetch import Fetch

        return Fetch(session_id, host, src, dest, copy_memory)

    def attach(self, session_id: str | None = None, name: str | None = None):
        from .actions.session_attach import Attach

        return Attach(session_id, name)

    def install_login_unit(self):
        from .actions.install_login_unit import InstallUnit

        return InstallUnit()

    def install_guard(self):
        from .actions.install_guard import InstallGuard

        return InstallGuard()

    def spawn(
        self,
        folder,
        prompt=None,
        name=None,
        staff: bool = False,
        description=None,
        settings: LaunchSettings = CLAUDE_DEFAULTS,
    ):
        from .actions.session_spawn import Spawn

        return Spawn(folder, prompt, name, staff, description, settings)

    def install_completion(self, shell=None):
        from .actions.install_completion import InstallCompletion

        return InstallCompletion(shell)

    def enable_remote_control(self):
        from .actions.install_remote_control import EnableRemoteControl

        return EnableRemoteControl()
