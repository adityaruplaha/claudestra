"""`claudestra setup`, the first-run walk-through at the user's terminal, and `claudestra uninstall`.

setup asks each question at a terminal and offers each step as the action it is (`Changes.offer`), so every step
is authorized, shown and confirmed as if run on its own, and --yes and --dry-run hold for each."""

from __future__ import annotations

import typer
from rich.text import Text

from .. import checks
from ..actions.install_completion import InstallCompletion
from ..actions.install_guard import InstallGuard
from ..actions.install_login_unit import InstallUnit
from ..actions.install_remote_control import EnableRemoteControl
from ..actions.machine import ChangeMachine
from ..actions.preferences_set import SetPreference
from ..actions.session_spawn import Spawn
from ..actions.staff_autostart import StaffAutostart
from ..actions.staff_scope import StaffScope
from ..actions.uninstall import Uninstall
from ..context import Context
from ..ops import completion, guard, remote_control
from ..ops import preferences as prefs
from ..preferences import PREFERENCES
from ..trust import machine_problem
from ..vocabulary import Kind, Scope
from . import prompt, select
from .base import app
from .output import Changes
from .preferences import value_of
from .ui import err, fail, out, text_only

MANAGER = select.DeviceManagers()
SSH = select.FreeText(
    "Its ssh address (user@host), if other machines connect to it; else leave empty:", "its ssh address"
)
NAME = select.FreeText("Its name:", "its name")


def _step(title: str, done: str | None) -> bool:
    """Print the step; True if it is still to do."""
    if done:
        out.print(Text.assemble(("done  ", "green"), (title, "bold"), (f"  {done}", "dim")))
        return False
    out.print(Text.assemble(("to do ", "yellow"), (title, "bold")))
    return True


def _do(steps: Changes, title: str, action) -> bool:
    """Offer one step's action, its plan shown first; whether it ran. A no, or a refusal, which is said, and setup
    goes on."""
    steps.offer(title, action, "Go ahead?")
    return steps.entry(title).done


@app.command()
@text_only
def setup(ctx: typer.Context) -> None:
    """Set claudestra up on this machine, a step at a time, skipping what is done (the user, at a terminal)."""
    c: Context = ctx.obj
    if not prompt.interactive():
        raise fail(
            "setup asks its questions at a terminal; run it there, or run each `claudestra install` step on its own"
        )
    if c.subject.kind != Kind.HUMAN or c.restricted:
        raise fail("setup is the user's, at a terminal with no Claude process in the chain that called it")
    host = c.machine.hostname
    steps = Changes()

    known = c.trust.machines.get(host.lower())
    why = machine_problem(host, c.machine.machine_id, c.trust.machines)
    if _step("this machine in trust.yaml", None if why else host):
        if known is not None:
            err.print(Text(f"{why}; fix it with `claudestra machine remove` and `machine add`", style="bold red"))
        else:
            _do(steps, "this machine", ChangeMachine(add=True, ssh=SSH.get().strip() or None))

    if _step("the guard", None if guard.missing(c.fs, c.trust.config) else "sessions are kept out of the config"):
        _do(steps, "the guard", InstallGuard())

    rc = remote_control.effective(c.fs)
    if _step("Remote Control for every session", f"on, by {rc[1]}" if rc[0] is True else None):
        _do(steps, "Remote Control", EnableRemoteControl())

    c.refresh()
    devices = c.trust.device_managers(c.model.sessions)
    if _step("a device-scope manager", ", ".join(d.name for d in devices) or None):
        _device_manager(c, steps)
        c.refresh()

    for d in c.trust.device_managers(c.model.sessions):
        if d.session not in c.trust.autostart(host) and prompt.confirm(f"Start {d.name} at login?", default=True):
            _do(steps, f"{d.name} at login", StaffAutostart(d.session, add=True))
    c.refresh()

    if c.trust.autostart(host):
        [r] = checks.run(checks.CheckInput(c.fs, c.trust, c.machine, c.chain, c.paths.unit), ["login-unit"])
        if _step("the login unit", r.detail if r.status == checks.PASS else None):
            _do(steps, "the login unit", InstallUnit())

    shell = completion.user_shell()
    done = completion.installed(shell, c.fs.home) if shell else "no completion for this shell"
    if _step(f"shell completion ({shell or 'unknown shell'})", done):
        _do(steps, "shell completion", InstallCompletion(shell))

    for key, value in prefs.load(c.trust.config).items():
        if _step(f"preference: {key}", f"{value} ({PREFERENCES[key].means(value)})" if value is not None else None):
            _do(steps, f"preference {key}", SetPreference(key, value=value_of(key)))

    out.print(Text("\nsetup has done what it can; `claudestra doctor` checks the rest.", style="bold"))


def _device_manager(c: Context, steps: Changes) -> None:
    """A device-scope manager for this machine: a staffer here given device scope, or a new one spawned."""
    got = MANAGER.get()
    if got == MANAGER.LATER:
        return
    if got == MANAGER.NEW:
        if c.claude is None:
            err.print(Text("claude is not on PATH, so no session can be spawned", style="bold red"))
            return
        name = NAME.get(default=f"{c.machine.hostname} manager")
        spawn = Spawn(
            folder=c.fs.home,
            prompt="You are being made this machine's device-scope manager under claudestra; the scope is granted "
            "just after you start. Wait for the user's first message, then read the claudestra skill and run "
            "`claudestra whoami` and `claudestra preferences list` before anything else.",
            name=name,
            staff=True,
            description=f"Manages the sessions on {c.machine.hostname}: organising them, and running what no "
            "folder manager holds.",
        )
        if not _do(steps, name, spawn):
            return
        got = spawn.session.id
        c.refresh()
    _do(steps, "device scope", StaffScope(got, scope=Scope.DEVICE))


@app.command()
def uninstall() -> Changes:
    """Take out the guard, shell completion and the login unit, so removing claudestra leaves nothing broken (the user only)."""
    changes = Changes()
    changes.one("claudestra", Uninstall(), style="green")
    return changes
