"""`claudestra install`: the parts claudestra puts in place on a machine, one at a time: the login unit, the
guard, Remote Control and shell completion. `setup` walks through them all."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.text import Text

from ..caller import Refused
from ..ops import completion as completion_ops
from ..ops import guard as guard_ops
from .base import Ctx, install_app
from .output import Changes
from .ui import OPTIONS, fail, refused

ShellArg = Annotated[
    str | None, typer.Argument(help="zsh, bash or fish; default: the user's shell.", show_default=False)
]


@install_app.command("login-unit")
def install_unit(ctx: typer.Context) -> Changes:
    """Install the login unit, which runs `claudestra autostart` at login (the user only; docs/architecture.md §7)."""
    c: Ctx = ctx.obj
    return _installed("login-unit", c.install_login_unit())


def _installed(part: str, action) -> Changes:
    """One part installed, as one action; what it did said in green."""
    changes = Changes()
    changes.one(part, action, show=green)
    return changes


def green(line: str) -> Text:
    return Text(line, style="green")


@install_app.command("guard")
def install_guard(
    ctx: typer.Context,
    managed: Annotated[
        bool, typer.Option("--managed", help="Print a drop-in for managed settings, and how to install it as root.")
    ] = False,
) -> Changes | None:
    """Keep sessions out of claudestra's config: deny rules and a hook in Claude Code's user settings (anyone)."""
    c: Ctx = ctx.obj
    if managed:
        if OPTIONS.json:
            raise fail("--managed prints text to paste; it has no JSON form")
        print("\n".join(guard_ops.managed(c.trust.config)))  # unwrapped, to be pasted
        return None
    return _installed("guard", c.install_guard())


@install_app.command("remote-control")
def enable_remote_control(ctx: typer.Context) -> Changes:
    """Turn Remote Control on for every session, which claudestra requires (the user only)."""
    c: Ctx = ctx.obj
    return _installed("remote-control", c.enable_remote_control())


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
        if OPTIONS.json:
            raise fail("--print prints a script; it has no JSON form")
        shell = shell or completion_ops.user_shell()
        if shell not in completion_ops.SHELLS:
            raise refused(Refused(f"no completion script for {shell!r}; choose zsh, bash or fish"))
        print(completion_ops.script(shell), end="")
        return None
    c: Ctx = ctx.obj
    return _installed("completion", c.install_completion(shell))
