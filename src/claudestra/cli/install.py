"""`claudestra install`: the parts claudestra puts in place on a machine, one at a time: the login unit, the
guard, Remote Control and shell completion. `setup` walks through them all."""

from __future__ import annotations

from typing import Annotated

import typer

from ..actions.base import Action
from ..actions.install_completion import InstallCompletion
from ..actions.install_guard import InstallGuard
from ..actions.install_login_unit import InstallUnit
from ..actions.install_remote_control import EnableRemoteControl
from ..context import Context
from ..errors import Refused
from ..ops import completion as completion_ops
from ..ops import guard as guard_ops
from .base import install_app
from .output import Changes
from .state import Cli
from .ui import fail

ShellArg = Annotated[
    str | None, typer.Argument(help="zsh, bash or fish; default: the user's shell.", show_default=False)
]


@install_app.command("login-unit")
def install_unit(ctx: typer.Context) -> Changes:
    """Install the login unit, which runs `claudestra autostart` at login (the user only; docs/architecture.md §7)."""
    return _installed("login-unit", InstallUnit())


def _installed(part: str, action: Action) -> Changes:
    """One part installed, as one action; what it did said in green."""
    changes = Changes()
    changes.one(part, action, style="green")
    return changes


@install_app.command("guard")
def install_guard(
    ctx: typer.Context,
    managed: Annotated[
        bool, typer.Option("--managed", help="Print a drop-in for managed settings, and how to install it as root.")
    ] = False,
) -> Changes | None:
    """Keep sessions out of claudestra's config: deny rules and a hook in Claude Code's user settings (anyone)."""
    c: Context = ctx.obj
    if managed:
        if Cli.current().options.json:
            raise fail("--managed prints text to paste; it has no JSON form")
        print("\n".join(guard_ops.managed(c.trust.config)))  # unwrapped, to be pasted
        return None
    return _installed("guard", InstallGuard())


@install_app.command("remote-control")
def enable_remote_control(ctx: typer.Context) -> Changes:
    """Turn Remote Control on for every session, which claudestra requires (the user only)."""
    return _installed("remote-control", EnableRemoteControl())


@install_app.command("completion")
def install_completion(
    ctx: typer.Context,
    shell: ShellArg = None,
    print_only: Annotated[
        bool, typer.Option("--print", help="Print the script instead, for a shell set up by hand.")
    ] = False,
) -> Changes | None:
    """Install completion for claudestra and clost in the user's shell (anyone; the plugin does it at each start)."""
    if print_only:
        if Cli.current().options.json:
            raise fail("--print prints a script; it has no JSON form")
        shell = shell or completion_ops.user_shell()
        if shell not in completion_ops.SHELLS:
            raise Refused(f"no completion script for {shell!r}; choose zsh, bash or fish")
        print(completion_ops.script(shell), end="")
        return None
    return _installed("completion", InstallCompletion(shell))
