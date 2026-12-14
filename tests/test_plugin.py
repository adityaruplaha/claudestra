"""claudestra and its Claude Code plugin say the same things: the version the plugin pins, the command line its
tools are built from, and the messages of the compaction channel are written into the plugin from the package
(plugin/generate.py), and what is written by hand beside them names the same version."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import typer.main

from claudestra.cli import app
from claudestra.cli.describe import describe
from claudestra.ops import compact

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"


def test_what_the_plugin_holds_of_claudestra_is_what_claudestra_says_now():
    """The version, the commands and the channel's messages in the plugin are the ones `plugin/generate.py` would
    write from the package as it stands."""
    checked = subprocess.run([sys.executable, PLUGIN / "generate.py", "--check"], capture_output=True, text=True)
    assert checked.returncode == 0, checked.stderr


def test_one_version_is_named_everywhere():
    """pyproject.toml gives the version; the plugin's manifest and the README's install command name the same one.
    The version the hooks pin is written from it, and held by the test above."""
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"]
    installs = re.findall(r"claudestra@v([0-9][^\s`]*)", (ROOT / "README.md").read_text())
    assert manifest == version
    assert installs and set(installs) == {version}
    assert f"export const VERSION = '{version}'" in (PLUGIN / "hooks" / "commands.ts").read_text()


def test_the_marketplace_lists_the_plugin():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert market["plugins"] == [{"name": "claudestra", "source": "./plugin"}]


def _leaves(command, path=()):
    subs = getattr(command, "commands", None)
    if not subs:
        yield path, command
        return
    for name, sub in subs.items():
        yield from _leaves(sub, (*path, name))


def test_the_command_line_describes_every_command_with_every_parameter_it_takes():
    """The description is the app's own: each command by the words that run it, each argument in the order it is
    given, each option under a flag the command accepts, and each choice the command line checks."""
    said = {tuple(c["path"]): c for c in describe()["commands"]}
    commands = dict(_leaves(typer.main.get_command(app)))
    assert said.keys() == commands.keys()
    for path, command in commands.items():
        given = {p["name"]: p for p in said[path]["parameters"]}
        shown = [p for p in command.params if not getattr(p, "hidden", False)]
        assert list(given) == [p.name for p in shown], path
        for p in shown:
            if p.param_type_name == "option":
                assert given[p.name]["flags"] == list(p.opts), (path, p.name)
    spawn = {p["name"]: p for p in said["session", "spawn"]["parameters"]}
    assert spawn["effort"]["choices"] == ["low", "medium", "high", "xhigh", "max"]
    assert (spawn["folder"]["kind"], spawn["staff"]["type"]) == ("argument", "boolean")
    assert said["session", "start"]["parameters"][0]["many"] and not said["config", "show"]["json"]
    assert describe()["global"] == {"json": ["--json"], "yes": ["--yes", "-y"], "dry": ["--dry-run", "-n"]}


def test_every_message_of_the_channel_carries_the_protocol():
    """A message written without naming a protocol carries this one, and a request is written with every field."""
    for model in compact.MESSAGES:
        assert model.model_fields["protocol"].default == compact.PROTOCOL
    request = compact.Request(id="r", records=True, force=False, by="the user, at a terminal")
    assert json.loads(request.model_dump_json()) == {
        "protocol": compact.PROTOCOL,
        "id": "r",
        "instructions": "",
        "records": True,
        "force": False,
        "by": "the user, at a terminal",
        "compact": True,
    }


def test_the_skills_name_only_commands_and_options_claudestra_has():
    """Every `claudestra …` a skill or the plugin's README writes out is a command the command line has, and
    every option written with it is one of that command's or one every command takes."""
    said = describe()
    commands = {tuple(c["path"]): c for c in said["commands"]}
    groups = {path[:i] for path in commands for i in range(1, len(path))}
    everywhere = {flag for flags in said["global"].values() for flag in flags} | {"--help", "--version"}
    texts = [*sorted((PLUGIN / "skills").glob("*/SKILL.md")), PLUGIN / "README.md"]
    assert len(texts) > 1
    for text in texts:
        for written in re.findall(r"`(?:claudestra|clost) ([a-z][^`]*)`", text.read_text()):
            words = written.split()
            named = [w for w in words if re.fullmatch(r"[a-z][a-z-]*", w)]
            path = next((tuple(named[:i]) for i in range(len(named), 0, -1) if tuple(named[:i]) in commands), None)
            if path is None:
                assert tuple(named[:1]) in groups, f"{text.parent.name}: `claudestra {written}` is no command"
                continue
            own = {flag for p in commands[path]["parameters"] for flag in p.get("flags", [])}
            for flag in re.findall(r"(?<![\w-])(--?[a-z][a-z-]*)", written):
                assert flag in own | everywhere, f"{text.parent.name}: `claudestra {written}` has no {flag}"
