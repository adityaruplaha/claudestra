"""Every use claudestra makes of what typer does not offer as public API, in this one module, so that a new typer
is checked against one short file. `pyproject.toml` holds typer to one minor version (`>=0.27,<0.28`) for these.

typer carries its own copy of click as `typer._click` and re-exports only a few of its names, so anything else of
click's is reached through that private package. Subclassing `typer.core.TyperGroup` and `TyperCommand`, and
overriding click's `main`, `make_context`, `invoke` and `resolve_command` on them, is the extension typer documents
for `cls=`, and is done in `cli/base.py`, not here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

# The context click hands a group's `invoke` and `resolve_command`. `typer.Context` is its subclass, and an
# override may not narrow a parameter to a subclass; a public name for click's own would replace this import.
from typer._click.core import Context as ClickContext

# The error click raises for a command line it cannot parse. typer re-exports its subclass `typer.BadParameter`
# alone; a public `typer.UsageError` would replace this import.
from typer._click.exceptions import UsageError

# Registers typer's completion protocols for zsh, bash and fish with click. typer calls it only for an app made
# with `add_completion=True`, which also gives the app `--install-completion`; claudestra installs completion
# itself (`install completion`), so it has to register them. No public function does only this.
from typer._completion_classes import completion_init

# The completion script typer writes for a shell. The public way to get it is to run the program with
# `_CLAUDESTRA_COMPLETE=source_<shell>` set, which costs a process each time the script is compared or installed.
from typer._completion_shared import get_completion_script

# The class typer builds for an option. typer's public way to declare an option is a parameter of the command's
# function; an option every command takes is built from this class, once, in place of one in every signature.
from typer.core import TyperOption

__all__ = ["ClickContext", "UsageError", "completion_init", "completion_script", "hidden_flag"]


def completion_script(prog_name: str, complete_var: str, shell: str) -> str:
    """The script that makes `shell` complete `prog_name`, asking it through the variable `complete_var`."""
    return get_completion_script(prog_name=prog_name, complete_var=complete_var, shell=shell)


def hidden_flag(flags: list[str], name: str, callback: Callable[[Any, Any, bool], None]) -> TyperOption:
    """An on/off option kept out of a command's help and of its function's arguments, whose value goes to
    `callback` alone."""
    return TyperOption(param_decls=[*flags, name], is_flag=True, hidden=True, expose_value=False, callback=callback)
