"""Write into the plugin what claudestra says of itself: `uv run python plugin/generate.py`.

hooks/commands.ts is the command line as `claudestra.cli.describe` gives it, which the plugin's tools
(hooks/tools.ts) are built from, with the version in pyproject.toml as the claudestra the plugin pins.
hooks/protocol.ts is the messages of the compaction channel as `claudestra.ops.compact` defines them. It is run
after any change to a command, an argument, an option or a message, and at a release; `--check` writes nothing and
fails if either file is not what it would write, which the tests run.
"""

from __future__ import annotations

import json
import sys
import tomllib
import types
from enum import Enum
from pathlib import Path
from typing import Union, get_args, get_origin

from pydantic import BaseModel

from claudestra.cli.describe import describe
from claudestra.ops import compact

PLUGIN = Path(__file__).parent
BY = "Written by `uv run python plugin/generate.py` and never by hand; a test fails when it is not what that writes."

COMMANDS_HEAD = """\
// claudestra's version (pyproject.toml) and its command line as it describes itself
// (src/claudestra/cli/describe.py): every command, with its arguments and options in the order the command line
// takes them. BY

export type Parameter = {
  name: string
  kind: 'argument' | 'option'
  type: 'string' | 'integer' | 'number' | 'boolean'
  many: boolean // an argument given any number of times, or an option that may be repeated
  required: boolean
  help: string
  flags?: string[] // an option's, the first being the one to pass
  choices?: string[]
}

export type Command = {
  path: string[] // the words that run it
  help: string
  json: boolean // whether it has a JSON form, under --json
  parameters: Parameter[]
}

""".replace("BY", BY)


def _command(command: dict) -> str:
    """A command on one line, then each of its parameters on a line of its own."""
    head = json.dumps({k: command[k] for k in ("path", "help", "json")}, ensure_ascii=False)[:-1]
    parameters = ",\n".join(f"      {json.dumps(p, ensure_ascii=False)}" for p in command["parameters"])
    return f'  {head}, "parameters": [' + (f"\n{parameters},\n    ]" if parameters else "]") + " },\n"


def commands() -> str:
    said = describe()
    version = tomllib.loads((PLUGIN.parent / "pyproject.toml").read_text())["project"]["version"]
    return (
        COMMANDS_HEAD
        + "// The claudestra these commands are, which the plugin pins.\n"
        + f"export const VERSION = '{version}'\n\n"
        + "// The flags every command takes after its name: for JSON, for no question asked, and for a dry run.\n"
        + f"export const GLOBAL: {{ json: string[]; yes: string[]; dry: string[] }} = {json.dumps(said['global'])}\n\n"
        + "export const COMMANDS: Command[] = [\n"
        + "".join(_command(c) for c in said["commands"])
        + "]\n"
    )


PROTOCOL_HEAD = f"""\
// The messages of the channel through which claudestra asks a session's plugin for a compaction or a records turn,
// as src/claudestra/ops/compact.py defines them: three files for each session in `compact/` in claudestra's state
// folder. {BY}

"""
SCALARS = {int: "number", float: "number", str: "string", bool: "boolean"}


def _type(annotation: object) -> tuple[str, str]:
    """A field's type as TypeScript writes it, and as `typeof` names a value of it."""
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return " | ".join(f"'{member.value}'" for member in annotation), "string"
    return SCALARS[annotation], SCALARS[annotation]


def _message(model: type[BaseModel]) -> str:
    """A message's type, and for the one the plugin reads, what each of its fields must be."""
    fields, checks = [], []
    for name, field in model.model_fields.items():
        optional = get_origin(field.annotation) in (Union, types.UnionType)
        [inner] = [a for a in get_args(field.annotation) if a is not type(None)] if optional else [field.annotation]
        written, checked = _type(inner)
        fields.append(f"  {name}{'?' if optional else ''}: {written}")
        if not optional:
            checks.append(f"{name}: '{checked}'")
    name = model.__name__
    said = " ".join((model.__doc__ or "").split())
    typed = f"// {said}\nexport type {name} = {{\n" + "\n".join(fields) + "\n}\n"
    if model is not compact.Request:
        return typed + "\n"
    return (
        typed + "// What each field of a request must be, for the plugin to check what it reads.\n"
        f"export const {name.upper()}_FIELDS: Record<string, string> = {{ {', '.join(checks)} }}\n\n"
    )


def protocol() -> str:
    return (
        PROTOCOL_HEAD
        + "// The protocol these messages are of; the plugin takes only requests that carry its own.\n"
        + f"export const PROTOCOL = {compact.PROTOCOL}\n\n"
        + "".join(_message(m) for m in compact.MESSAGES)
    ).rstrip() + "\n"


WRITES = {PLUGIN / "hooks" / "commands.ts": commands, PLUGIN / "hooks" / "protocol.ts": protocol}


def main(args: list[str]) -> int:
    if args == ["--check"]:
        stale = [path for path, text in WRITES.items() if not path.is_file() or path.read_text() != text()]
        for path in stale:
            print(f"{path} is not what claudestra says; run `uv run python plugin/generate.py`", file=sys.stderr)
        return 1 if stale else 0
    for path, text in WRITES.items():
        path.write_text(text())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
