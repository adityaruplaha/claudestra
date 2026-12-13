"""Each machine's record of the config layouts it reads (docs/architecture.md §6.1).

The config folder is shared between machines that may run different releases, so each machine keeps a record in
it, `machines.d/<hostname>.yaml`, written by that machine alone: its claudestra and the newest layout of each kind
it reads (layouts.py). Any command rewrites it when it differs. A migration that would leave a file in a layout
another machine cannot read by its record is refused, naming the machine; a machine with no record reads only
version 1 of each.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..layouts import LAYOUTS, Layout
from ..portable import atomic_write_text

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
