"""The layouts of claudestra's config files and how each is brought up to date (docs/architecture.md §6.1).

Every kind of config file (trust.yaml, the staff files, preferences.yaml, the open-items files) has a layout version,
written in the file as `version` (a file without one is version 1), and an ordered list of steps, each taking the
file as plain data from version N to N+1 and saying what it changed. claudestra reads an older file by applying the
steps in memory, so the rest of it reads only the current layout; `claudestra config migrate`, the user's, writes
the files out at their current versions. A file newer than this claudestra reads is refused, naming the update.

The config folder is shared between machines that may run different releases, so each machine keeps a record in
it, `machines.d/<hostname>.yaml`, written by that machine alone: its claudestra and the newest layout of each kind
it reads. Any command rewrites it when it differs. A migration that would leave a file in a layout another machine
cannot read by its record is refused, naming the machine; a machine with no record reads only version 1 of each.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..portable import atomic_write_text

Step = Callable[[dict], list[str]]  # plain data at version N, changed in place to N+1; what changed, a line each


@dataclass(frozen=True)
class Layout:
    """A kind of config file: its name, its key in a machine's record, its current version, and its steps."""

    name: str
    key: str
    version: int
    steps: Mapping[int, Step]

    def version_of(self, raw: dict) -> int:
        from ..caller import Refused  # caller reads trust.yaml through this module

        v = raw.get("version", 1)
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise Refused(f"{self.name}: version must be a whole number from 1, not {v!r}")
        return v

    def upgrade(self, raw: dict, label: str | None = None) -> tuple[dict, list[str]]:
        """`raw` brought to the current version, as a copy, and what changed; a newer one is refused."""
        from ..caller import Refused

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

V1_PROTECTED = ("folder-bound", "no-trash")  # what a protected folder meant in version 1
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
            if verb in V1_ACTIONS:
                out.append(f"permissions: {verb} becomes {V1_ACTIONS[verb]}")
            into = renamed.setdefault(V1_ACTIONS.get(verb, verb), {})
            for k, slugs in (entry or {}).items():
                into[k] = list(dict.fromkeys([*into.get(k, []), *slugs]))
        raw["permissions"] = renamed
    return out


TRUST = Layout("trust.yaml", "trust", 2, {1: _trust_1_to_2})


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

LAYOUTS = (TRUST, STAFF, PREFERENCES, OPEN_ITEMS)


# --- each machine's record of what it reads ------------------------------------------------------------------------

RECORDS = "machines.d"
RECORD_HEADER = (
    "# Written by claudestra on this machine, and by no other, whenever its claudestra changes: what it runs and the\n"
    "# newest layout of each config file it reads. Another machine reads it before a migration.\n"
)


def record_path(config: Path, host: str) -> Path:
    return config / RECORDS / f"{host}.yaml"


def ours(version: str) -> dict:
    """This claudestra's record: its version, and the newest layout of each kind it reads."""
    return {"claudestra": version, "reads": {layout.key: layout.version for layout in LAYOUTS}}


def read_record(config: Path, host: str) -> dict | None:
    """A machine's record, or None where none has arrived (or it cannot be read)."""
    d = config / RECORDS
    found = next((f for f in d.glob("*.yaml") if f.stem.lower() == host.lower()), None) if d.is_dir() else None
    if found is None:
        return None
    try:
        raw = yaml.safe_load(found.read_text())
    except (OSError, yaml.YAMLError):
        return None
    return raw if isinstance(raw, dict) and isinstance(raw.get("reads"), dict) else None


def keep_record(config: Path, host: str, version: str) -> bool:
    """Write this machine's record where it differs from what is there; whether it was written."""
    want = ours(version)
    if read_record(config, host) == want:
        return False
    p = record_path(config, host)
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(p, RECORD_HEADER + yaml.safe_dump(want, sort_keys=False))
    return True


def reads(config: Path, host: str, layout: Layout) -> int:
    """The newest layout of a kind a machine reads, by its record; version 1 without one."""
    rec = read_record(config, host)
    v = (rec or {}).get("reads", {}).get(layout.key, 1)
    return v if isinstance(v, int) else 1


def unable(config: Path, others: list[str], layout: Layout, version: int) -> list[str]:
    """Of the other machines, those whose record says they cannot read `layout` at `version`, each with why."""
    out = []
    for host in others:
        v = reads(config, host, layout)
        if v < version:
            rec = read_record(config, host)
            why = (
                f"its record (claudestra {rec.get('claudestra', '?')}) reads {layout.name} up to version {v}"
                if rec
                else "no record of what it reads has arrived from it"
            )
            out.append(f"{host}: {why}")
    return out
