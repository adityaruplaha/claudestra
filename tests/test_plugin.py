"""claudestra's Claude Code plugin pins the claudestra it installs: plugin.json, the hooks module and the
package must name one version, or a session would install one claudestra while the plugin expects another."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_plugin_pins_the_package_version():
    package = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    manifest = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text())["version"]
    [pinned] = re.findall(r"export const VERSION = '([^']+)'", (ROOT / "plugin" / "hooks" / "register.ts").read_text())
    assert package == manifest == pinned


def test_the_marketplace_lists_the_plugin():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert market["plugins"] == [{"name": "claudestra", "source": "./plugin"}]


# What stays off the plugin's tools: the user's alone, which claudestra refuses a session anyway, what needs
# a terminal, what the plugin runs itself, and claudestra's own help and version.
NOT_TOOLS = {
    ("autostart",),
    ("config", "migrate"),
    ("help",),
    ("install", "completion"),
    ("install", "guard"),
    ("install", "login-unit"),
    ("install", "remote-control"),
    ("machine", "add"),
    ("machine", "remove"),
    ("permissions", "allow"),
    ("permissions", "deny"),
    ("permissions", "reset"),
    ("preferences", "set"),
    ("session", "attach"),
    ("session", "fetch"),
    ("session", "send"),
    ("setup",),
    ("trash", "purge"),
    ("uninstall",),
    ("version",),
}


def _commands(command, path=()):
    subs = getattr(command, "commands", None)
    if not subs:
        yield path
        return
    for name, sub in subs.items():
        yield from _commands(sub, (*path, name))


def test_every_command_a_session_may_run_is_a_plugin_tool():
    """Each command is a tool, whose argv starts with the command's words, or is named in NOT_TOOLS."""
    import typer.main

    from claudestra.cli import app

    source = (ROOT / "plugin" / "hooks" / "tools.ts").read_text()
    heads = re.findall(r"argv: (?:i|\(\)) => \[\s*((?:'[a-z-]+',?\s*)+)", source)
    tools = {tuple(re.findall(r"'([a-z-]+)'", h)) for h in heads}
    commands = set(_commands(typer.main.get_command(app)))
    missing = {c for c in commands - NOT_TOOLS if not any(t[: len(c)] == c for t in tools)}
    assert not missing, f"commands with no tool: {sorted(missing)}"
    assert commands >= NOT_TOOLS, f"NOT_TOOLS names what is no command: {sorted(NOT_TOOLS - commands)}"
