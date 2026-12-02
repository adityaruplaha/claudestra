"""`claudestra install`: the parts claudestra puts in place on a machine, one at a time: the login unit, the
guard, Remote Control and shell completion. `setup` walks through them all."""

from __future__ import annotations

from typing import Annotated

import typer

from ..caller import Refused
from ..ops import completion as completion_ops
from ..ops import guard as guard_ops
from .base import Ctx, install_app, refusing
from .ui import (
    Dry,
    Yes,
    go_ahead,
    lines,
    refused,
)

ShellArg = Annotated[
    str | None, typer.Argument(help="zsh, bash or fish; default: the user's shell.", show_default=False)
]


@install_app.command("login-unit")
def install_unit(ctx: typer.Context, dry: Dry = False, yes: Yes = False) -> None:
    """Install the login unit, which runs `claudestra autostart` at login (the user only; docs/architecture.md §7)."""
    c: Ctx = ctx.obj
    lines(refusing(lambda: c.install_login_unit().perform(go_ahead(yes, dry))) or [], "green")


@install_app.command("guard")
def install_guard(
    ctx: typer.Context,
    managed: Annotated[
        bool, typer.Option("--managed", help="Print a drop-in for managed settings, and how to install it as root.")
    ] = False,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Keep sessions out of claudestra's config: deny rules and a hook in Claude Code's user settings (anyone)."""
    c: Ctx = ctx.obj
    if managed:
        print("\n".join(guard_ops.managed(c.trust.config)))  # unwrapped, to be pasted
        return
    lines(refusing(lambda: c.install_guard().perform(go_ahead(yes, dry))) or [], "green")


@install_app.command("remote-control")
def enable_remote_control(ctx: typer.Context, dry: Dry = False, yes: Yes = False) -> None:
    """Turn Remote Control on for every session, which claudestra requires (the user only)."""
    c: Ctx = ctx.obj
    lines(refusing(lambda: c.enable_remote_control().perform(go_ahead(yes, dry))) or [], "green")


@install_app.command("completion")
def install_completion(
    ctx: typer.Context,
    shell: ShellArg = None,
    print_only: Annotated[
        bool, typer.Option("--print", help="Print the script instead, for a shell set up by hand.")
    ] = False,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Install completion for claudestra and clost in the user's shell (anyone; the plugin does it at each start)."""
    if print_only:
        shell = shell or completion_ops.user_shell()
        if shell not in completion_ops.SHELLS:
            raise refused(Refused(f"no completion script for {shell!r}; choose zsh, bash or fish"))
        print(completion_ops.script(shell), end="")
        return
    c: Ctx = ctx.obj
    lines(refusing(lambda: c.install_completion(shell).perform(go_ahead(yes, dry))) or [], "green")
