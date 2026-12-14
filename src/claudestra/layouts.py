"""The layouts of claudestra's config files and how each is brought up to date (docs/architecture.md §6.1).

Every kind of config file (trust.yaml, the staff files, preferences.yaml, the open-items files) has a layout version,
written in the file as `version` (a file without one is version 1), and an ordered list of steps, each taking the
file as plain data from version N to N+1 and saying what it changed. claudestra reads an older file by applying the
steps in memory, so the rest of it reads only the current layout; `claudestra config migrate`, the user's, writes
the files out at their current versions. A file newer than this claudestra reads is refused, naming the update.
A kind's `ConfigFile` (config_file.py, declared in config.py) reads and writes its files through its layout, so a
new version of a kind is its step here and the version beside it.

This module imports nothing from the package but the refusal and the vocabulary, so that whatever reads a config file
can use it.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .errors import Refused
from .vocabulary import Case, RuleName, Tag

Step = Callable[[dict], list[str]]  # plain data at version N, changed in place to N+1; what changed, a line each


@dataclass(frozen=True)
class Layout:
    """A kind of config file: its name, its key in a machine's record, its current version, and its steps."""

    name: str
    key: str
    version: int
    steps: Mapping[int, Step]

    def version_of(self, raw: dict) -> int:
        v = raw.get("version", 1)
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise Refused(f"{self.name}: version must be a whole number from 1, not {v!r}")
        return v

    def upgrade(self, raw: dict, label: str | None = None) -> tuple[dict, list[str]]:
        """`raw` brought to the current version, as a copy, and what changed; a newer one is refused."""
        label = label or self.name
        v = self.version_of(raw)
        if v > self.version:
            raise Refused(
                f"{label} is version {v}, and this claudestra reads up to version {self.version}; update claudestra"
            )
        out, raw = [], copy.deepcopy(raw)
        while v < self.version:
            try:
                out += self.steps[v](raw)
            except (AttributeError, KeyError, TypeError, ValueError) as e:
                raise Refused(f"{label} cannot be read as version {v} ({e}); fix it by hand") from e
            v += 1
            raw["version"] = v
        return raw, out


# --- trust.yaml --------------------------------------------------------------------------------------------------

V1_PROTECTED = (Tag.FOLDER_BOUND, Tag.NO_TRASH)  # what a protected folder meant in version 1
# Version 2 names each action as its command is typed (docs/design.md §4); version 1's names, as `permissions` wrote
# them, and what each became. Two that became one share their allows and denies.
V1_ACTIONS = {
    "start": "session start",
    "stop": "session stop",
    "type": "session type",
    "attach": "session attach",
    "compact": "session compact",
    "spawn": "session spawn",
    "move": "session move",
    "rename": "session rename",
    "send": "session send",
    "fetch": "session fetch",
    "hire": "staff hire",
    "dismiss": "staff dismiss",
    "rotate": "staff rotate",
    "describe": "staff describe",
    "local-folder assign": "staff local-folder assign",
    "local-folder remove": "staff local-folder remove",
    "trust grant": "staff scope",
    "trust revoke": "staff scope",
    "trust autostart": "staff autostart",
    "trust protect": "tags",
    "trust tag": "tags",
    "trash": "trash add",
    "restore": "trash restore",
    "purge": "trash purge",
    "guard": "install guard",
    "completion": "install completion",
    "install": "install login-unit",
    "remote-control": "install remote-control",
    "trust machine": "machine",
    "trust migrate": "config migrate",
    "trust permissions": "permissions",
    "preferences": "preferences set",
}


def _trust_1_to_2(raw: dict) -> list[str]:
    """A protected folder becomes one tagged folder-bound and no-trash; each action is named as its command is
    typed, two that became one sharing their allows and denies."""
    out = []
    for host, mc in (raw.get("machines") or {}).items():
        if isinstance(mc, dict) and (folders := mc.get("protected")):
            mc["protected"] = [{"folder": f, "tags": list(V1_PROTECTED)} for f in folders]
            out += [f"{f} on {host}: protected becomes tags {', '.join(V1_PROTECTED)}" for f in folders]
    if perms := raw.get("permissions"):
        renamed: dict[str, dict[str, list[str]]] = {}
        for verb, entry in perms.items():
            name = str(verb)
            if name in V1_ACTIONS:
                out.append(f"permissions: {name} becomes {V1_ACTIONS[name]}")
            into = renamed.setdefault(V1_ACTIONS.get(name, name), {})
            for k, slugs in (entry or {}).items():
                into[k] = list(dict.fromkeys([*into.get(k, []), *slugs]))
        raw["permissions"] = renamed
    return out


# Version 3 writes a rule that covers one case of a command under that command's `cases`, by the case's name, and
# names the rule of `audit --fix` as it is typed; version 2 wrote each as a phrase of its own. Version 2's names, and
# the rule each became: the command, and the case of it.
V2_RULES = {
    "rotate a staffer in trust.yaml": RuleName("staff rotate", Case.SCOPED_STAFFER),
    "purge moved copies": RuleName("trash purge", Case.MOVED_COPIES),
    "restore a specialist": RuleName("trash restore", Case.OWN_FOLDER),
    "fix the audit": RuleName("audit --fix"),
}


def _trust_2_to_3(raw: dict) -> list[str]:
    """A rule written as a phrase goes under its command, among its cases where it is one."""
    out = []
    perms = raw.get("permissions") or {}
    for old, name in V2_RULES.items():
        if old not in perms:
            continue
        entry = perms.pop(old) or {}
        if name.case is None:
            perms[name.command] = entry
        else:
            command = perms.setdefault(name.command, {}) or {}
            command.setdefault("cases", {})[str(name.case)] = entry
            perms[name.command] = command
        out.append(f"permissions: {old} becomes {name}")
    return out


TRUST = Layout("trust.yaml", "trust", 3, {1: _trust_1_to_2, 2: _trust_2_to_3})


# --- preferences.yaml --------------------------------------------------------------------------------------------

# Preferences claudestra no longer has, and what took their place.
RETIRED = {
    "compact-before-stop": "`session stop` brings a running staffer's records up to date first, and `--compact` or "
    "`compact-when` compacts it",
    "compact-at": "Claude Code's own automatic compaction keeps a busy staffer's context in bounds",
}


def _preferences_1_to_2(raw: dict) -> list[str]:
    """The retired preferences go. Version 2 also has preferences version 1 does not, which an older claudestra
    would drop the next time it wrote the file."""
    out = []
    for k, why in RETIRED.items():
        if k in raw:
            del raw[k]
            out.append(f"{k}: retired ({why})")
    return out


# Preferences renamed, by their old names.
RENAMED = {"compact-at-stop": "compact-when"}


def _preferences_2_to_3(raw: dict) -> list[str]:
    """The renamed preferences take their new names, keeping their values."""
    out = []
    for old, new in RENAMED.items():
        if old in raw:
            raw[new] = raw.pop(old)
            out.append(f"{old}: renamed {new}")
    return out


PREFERENCES = Layout("preferences.yaml", "preferences", 3, {1: _preferences_1_to_2, 2: _preferences_2_to_3})

# --- the staff files and the open items, each still in its first layout ---------------------------------------------

STAFF = Layout("staff files", "staff", 1, {})
OPEN_ITEMS = Layout("open items", "open-items", 1, {})

# The layouts of the config folder, which machines share: each machine's record says the newest of each it reads.
LAYOUTS = (TRUST, STAFF, PREFERENCES, OPEN_ITEMS)

# A trash entry's manifest stays on the machine that wrote it, so no record lists it.
MANIFEST = Layout("trash manifests", "manifest", 1, {})
