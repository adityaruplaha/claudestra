"""`claudestra setup`, the first-run walk-through at the user's terminal, and `claudestra uninstall`.

setup asks each question at a terminal and performs each step as the action it is, so every step is authorized,
shown and confirmed as if run on its own."""

from __future__ import annotations

import shutil

import questionary
import typer
from rich.text import Text

from .. import checks
from ..actions.machine import ChangeMachine
from ..actions.preferences_set import SetPreference
from ..actions.staff_autostart import StaffAutostart
from ..actions.staff_scope import StaffScope
from ..caller import Refused
from ..ops import completion, guard, remote_control
from ..ops import preferences as prefs
from ..trust import machine_problem
from . import listing, select
from .base import Ctx, app
from .output import Changes
from .preferences import value_of
from .ui import OPTIONS, err, fail, go_ahead, interactive, out, text_only


def _step(title: str, done: str | None) -> bool:
    """Print the step; True if it is still to do."""
    if done:
        out.print(Text.assemble(("done  ", "green"), (title, "bold"), (f"  {done}", "dim")))
        return False
    out.print(Text.assemble(("to do ", "yellow"), (title, "bold")))
    return True


def _do(action, dry: bool) -> bool:
    """Perform one step's action, asking first; whether it ran. A refusal is said, and setup goes on."""
    try:
        action.perform(go_ahead(False, dry))
        return not dry
    except Refused as e:
        err.print(Text(f"refused: {e}", style="bold red"))
        return False
    except typer.Exit:  # declined at the question
        return False


@app.command()
@text_only
def setup(ctx: typer.Context) -> None:
    """Set claudestra up on this machine, a step at a time, skipping what is done (the user, at a terminal)."""
    c: Ctx = ctx.obj
    if not interactive():
        raise fail(
            "setup asks its questions at a terminal; run it there, or run each `claudestra install` step on its own"
        )
    if c.subject.kind != "human" or c.restricted:
        raise fail("setup is the user's, at a terminal with no Claude process in the chain that called it")
    host = c.machine.hostname
    dry = OPTIONS.dry

    known = c.trust.machines.get(host.lower())
    why = machine_problem(host, c.machine.machine_id, c.trust.machines)
    if _step("this machine in trust.yaml", None if why else host):
        if known is not None:
            err.print(Text(f"{why}; fix it with `claudestra machine remove` and `machine add`", style="bold red"))
        else:
            ssh = select.Text(
                "Its ssh address (user@host), if other machines connect to it; else leave empty:", ""
            ).get()
            _do(ChangeMachine(True, ssh=ssh.strip() or None), dry)

    if _step("the guard", None if guard.missing(c.fs, c.trust.config) else "sessions are kept out of the config"):
        _do(c.install_guard(), dry)

    rc = remote_control.effective(c.fs)
    if _step("Remote Control for every session", f"on, by {rc[1]}" if rc[0] is True else None):
        _do(c.enable_remote_control(), dry)

    c.refresh()
    devices = c.trust.device_managers()
    if _step("a device-scope manager", ", ".join(d.name for d in devices) or None):
        _device_manager(c, dry)
        c.refresh()

    for d in c.trust.device_managers():
        if (
            d.session not in c.trust.autostart(host)
            and questionary.confirm(f"Start {d.name} at login?", default=True).ask()
        ):
            _do(StaffAutostart(d.session, True), dry)
    c.refresh()

    if c.trust.autostart(host):
        r = checks.check_login_unit(c.fs, False, c.trust, c.machine)
        if _step("the login unit", r.detail if r.status == checks.PASS else None):
            _do(c.install_login_unit(), dry)

    shell = completion.user_shell()
    done = completion.installed(shell, c.fs.home) if shell else "no completion for this shell"
    if _step(f"shell completion ({shell or 'unknown shell'})", done):
        _do(c.install_completion(shell), dry)

    for key, pref in prefs.PREFERENCES.items():
        chosen = prefs.load(c.trust.config)  # afresh, since an answer above may make this one moot
        if pref.moot and chosen.get(pref.moot[0]) == pref.moot[1]:
            continue
        value = chosen[key]
        if _step(
            f"preference: {key}", f"{value} ({prefs.PREFERENCES[key].means(value)})" if value is not None else None
        ):
            _do(SetPreference(key, value_of(key)), dry)

    out.print(Text("\nsetup has done what it can; `claudestra doctor` checks the rest.", style="bold"))


def _device_manager(c: Ctx, dry: bool) -> None:
    """A device-scope manager for this machine: a staffer here given device scope, or a new one spawned."""
    here = [sf for sf in c.trust.staff if sf.folder is not None and c.trust.scope(sf.session) is None]
    rows = [("new", (listing.name("new"), listing.dim(f"spawn a new session in {c.fs.home}")))]
    rows += [(sf.session, (listing.name(sf.name), listing.short_id(sf.session))) for sf in here]
    rows += [("", (listing.dim("not now"), ""))]
    got = select.pick("Which session manages this machine?", rows, "a session") or None
    if got is None:
        return
    if got == "new":
        claude = shutil.which("claude")
        if not claude:
            err.print(Text("claude is not on PATH, so no session can be spawned", style="bold red"))
            return
        name = select.Text("Its name:", "its name", f"{c.machine.hostname} manager").get()
        spawn = c.spawn(
            c.fs.home,
            claude,
            "You are being made this machine's device-scope manager under claudestra; the scope is granted just "
            "after you start. Wait for the user's first message, then read the claudestra skill and run "
            "`claudestra whoami` and `claudestra preferences list` before anything else.",
            name,
            True,
            f"Manages the sessions on {c.machine.hostname}: organising them, and running what no folder manager holds.",
        )
        if not _do(spawn, dry) or dry:
            return
        got = spawn.session.id
        c.refresh()
    _do(StaffScope(got, "device"), dry)


@app.command()
def uninstall() -> Changes:
    """Take out the guard, shell completion and the login unit, so removing claudestra leaves nothing broken (the user only)."""
    from ..actions.uninstall import Uninstall
    from .install import green

    changes = Changes()
    changes.one("claudestra", Uninstall(), show=green)
    return changes
