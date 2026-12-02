"""Writing trust.yaml, for the commands that change it (docs/architecture.md §6.1).

The file is claudestra's to write, in its own layout: its version, machines, then sessions, each session ID
followed by a comment with the session's current name, then the permissions that differ from the defaults. The
comments are generated on every write, so they never go stale, and a comment written by hand does not survive
the next change. A change is written only in the current layout, so a file in an older one is migrated first,
at the user's terminal (`migrate`).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import yaml

from ..caller import Refused
from ..portable import atomic_write_text
from ..trust import V1_ACTIONS, V1_PROTECTED, VERSION, renamed_actions

HEADER = (
    "# Written by claudestra; change it with its commands (`staff scope`, `staff autostart`, `tags`, `machine`,\n"
    "# `permissions`). The comment after each session ID is that session's name, regenerated on every change.\n"
)


def read(path: Path) -> dict:
    """trust.yaml as plain data, with both sections present."""
    raw = (yaml.safe_load(path.read_text()) or {}) if path.is_file() else {}
    if not isinstance(raw, dict):
        raise Refused(f"{path} is not a mapping; fix it by hand first")
    raw["machines"] = raw.get("machines") or {}
    raw["sessions"] = raw.get("sessions") or {}
    raw["version"] = raw.get("version", 1 if path.is_file() else VERSION)
    return raw


# --- migrations: each takes trust.yaml from one version to the next, and says what it changed ----------------


def _v1_to_v2(raw: dict) -> list[str]:
    out = []
    for host, mc in raw["machines"].items():
        folders = mc.get("protected") or []
        mc["protected"] = [{"folder": f, "tags": sorted(V1_PROTECTED)} for f in folders]
        out += [f"{f} on {host}: protected becomes tags {', '.join(sorted(V1_PROTECTED))}" for f in folders]
    perms = raw.get("permissions") or {}
    out += [f"permissions: {v} becomes {V1_ACTIONS[v]}" for v in perms if v in V1_ACTIONS]
    if perms:
        raw["permissions"] = renamed_actions(perms)
    return out


MIGRATIONS = {1: _v1_to_v2}


def migrate(raw: dict) -> list[str]:
    """Bring `raw` up to the current version in place; what changed, a line each."""
    out = []
    while raw["version"] < VERSION:
        out += MIGRATIONS[raw["version"]](raw)
        raw["version"] += 1
    return out


def _q(v: object) -> str:
    """A scalar as YAML writes it, quoted only where it has to be."""
    s = yaml.safe_dump(v, default_flow_style=True, allow_unicode=True, width=10_000).strip()
    return s[:-4].rstrip() if s.endswith("\n...") else s.removesuffix("...").rstrip()


def _comment(sid: str, name_of: Callable[[str], str | None]) -> str:
    """ " # <its name>", or nothing where the session has no name."""
    name = (name_of(sid) or "").replace("\n", " ").strip()
    return f" # {name}" if name else ""


def emit(raw: dict, name_of: Callable[[str], str | None]) -> str:
    out = [HEADER, f"version: {raw['version']}", ""]
    if raw["machines"]:
        out.append("machines:")
        for host, mc in raw["machines"].items():
            out.append(f"  {_q(str(host))}:")
            out.append(f"    home: {_q(mc['home'])}")
            out.append(f"    machine_id: {_q(mc['machine_id'])}")
            if mc.get("ssh"):
                out.append(f"    ssh: {_q(mc['ssh'])}")
            if mc.get("autostart"):
                out.append("    autostart:")
                out += [f"      - {sid}{_comment(sid, name_of)}" for sid in mc["autostart"]]
            if mc.get("protected"):
                out.append("    protected:")
                for e in mc["protected"]:
                    out.append(f"      - folder: {_q(e['folder'])}")
                    out.append(f"        tags: [{', '.join(_q(t) for t in e['tags'])}]")
        out.append("")
    if raw["sessions"]:
        out.append("sessions:")
        for sid, entry in raw["sessions"].items():
            out.append(f"  {sid}:{_comment(sid, name_of)}")
            if entry.get("scope"):
                out.append(f"    scope: {_q(entry['scope'])}")
            if entry.get("tags"):
                out.append(f"    tags: [{', '.join(_q(t) for t in entry['tags'])}]")
        out.append("")
    if raw.get("permissions"):
        out.append("permissions:")
        for verb, entry in raw["permissions"].items():
            out.append(f"  {_q(str(verb))}:")
            for k in ("allow", "deny"):
                if entry.get(k):
                    out.append(f"    {k}: [{', '.join(_q(x) for x in entry[k])}]")
    return "\n".join(out).rstrip() + "\n"


def _tidy(raw: dict) -> None:
    """Drop the empty parts the layout leaves out, so what is written reads back the same."""
    for mc in raw["machines"].values():
        for k in ("ssh", "autostart", "protected"):
            if not mc.get(k):
                mc.pop(k, None)
    for sid in list(raw["sessions"]):
        entry = raw["sessions"][sid]
        for k in ("scope", "tags"):
            if not entry.get(k):
                entry.pop(k, None)
        if not entry:
            del raw["sessions"][sid]
    perms = raw.get("permissions") or {}
    for verb in list(perms):
        for k in ("allow", "deny"):
            if not perms[verb].get(k):
                perms[verb].pop(k, None)
        if not perms[verb]:
            del perms[verb]
    if not perms:
        raw.pop("permissions", None)


def change(path: Path, edit: Callable[[dict], None], name_of: Callable[[str], str | None]) -> str | None:
    """Apply `edit` to trust.yaml and write it back; returns the text before, for an undo (None if it
    did not exist). What is written must load again as it was emitted."""
    before = path.read_text() if path.is_file() else None
    raw = read(path)
    if raw["version"] != VERSION:
        raise Refused(
            f"trust.yaml is version {raw['version']}; the user brings it to version {VERSION} with "
            "`claudestra config migrate` at a terminal before anything in it changes"
        )
    edit(raw)
    _write(path, raw, name_of)
    return before


def migrated(path: Path, name_of: Callable[[str], str | None]) -> tuple[str, list[str]]:
    """Write trust.yaml in the current layout; (the text before, for an undo; what changed, a line each)."""
    before = path.read_text()
    raw = read(path)
    if raw["version"] > VERSION:
        raise Refused(f"trust.yaml is version {raw['version']}, newer than this claudestra; update claudestra")
    changed = migrate(raw)
    _write(path, raw, name_of)
    return before, changed


def _write(path: Path, raw: dict, name_of: Callable[[str], str | None]) -> None:
    _tidy(raw)
    text = emit(raw, name_of)
    if (yaml.safe_load(text) or {}) != {k: v for k, v in raw.items() if v}:  # only the header loads as None
        raise Refused("claudestra would write a trust.yaml that does not read back as intended; nothing changed")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, text)


def restore(path: Path, before: str | None) -> None:
    """Put trust.yaml back as it was before a change."""
    if before is None:
        path.unlink()
    else:
        atomic_write_text(path, before)
