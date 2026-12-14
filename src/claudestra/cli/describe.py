"""The command line described as data: every command with its arguments and options, read from the app itself.

What is built from the command line elsewhere is built from this description, so it cannot say something the command
line does not: the plugin's tools take each option's flag, type and choices from the copy `plugin/commands.py`
writes into the plugin, and a test holds that copy to the app.
"""

from __future__ import annotations

from typing import Any

import typer.main

from .base import GLOBAL_FLAGS, app

# How a parameter's value is written, by the name click gives its type.
TYPES = {"text": "string", "integer": "integer", "float": "number", "boolean": "boolean", "choice": "string"}


def _parameter(param: Any) -> dict[str, Any]:
    """One argument or option: an argument is given by position, an option by the first of its `flags`."""
    said: dict[str, Any] = {
        "name": param.name,
        "kind": param.param_type_name,
        "type": TYPES.get(param.type.name, "string"),  # a path, or anything else, is given as text
        "many": param.nargs == -1 or bool(getattr(param, "multiple", False)),
        "required": param.required,
        "help": getattr(param, "help", None) or "",
    }
    if param.param_type_name == "option":
        said["flags"] = list(param.opts)
    if choices := getattr(param.type, "choices", None):
        said["choices"] = [str(getattr(c, "value", c)) for c in choices]
    return said


def _commands(command: Any, path: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    subs = getattr(command, "commands", None)
    if subs:
        return [c for name, sub in subs.items() for c in _commands(sub, (*path, name))]
    return [
        {
            "path": list(path),
            "help": " ".join((command.help or "").split()),
            "json": not getattr(command.callback, "text_only", False),
            "parameters": [_parameter(p) for p in command.params if not getattr(p, "hidden", False)],
        }
    ]


def describe() -> dict[str, Any]:
    """`global`: the flags every command takes after its name, by what each is for. `commands`: every command, by
    the words that run it, with whether it has a JSON form and its own arguments and options in the order the
    command line takes them."""
    return {"global": dict(GLOBAL_FLAGS), "commands": _commands(typer.main.get_command(app))}
