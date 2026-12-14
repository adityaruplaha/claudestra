"""The files claudestra keeps, each kind declared once, and the reading of the config folder
(docs/architecture.md §6).

A kind is a `ConfigFile` (config_file.py): its layout, its model, its header, the wording of its failures and what
a failure costs. trust.yaml, the staff files, preferences.yaml and the open-items files live in the config folder,
which `files` lists; a trash entry's manifest lives beside what was trashed. `load` reads trust.yaml and the staff
files into the `Trust` the rest of claudestra asks.

trust.yaml is written in claudestra's own layout: its version, machines, then sessions, each session ID followed by
a comment with the session's current name, then the permissions that differ from the defaults, under comments that
say what the section means and what each rule in it covers. The comments are generated on every write, so they
never go stale, and a comment written by hand does not survive the next change.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from . import layouts, preferences, schema
from .claude_fs import UUID
from .config_file import Comment, ConfigFile, in_its_folder
from .trust import MachineConf, Protection, StaffFile, Trust, expand
from .vocabulary import Kind, Relation, RuleName, Scope, Tag

TRUST_FILE = "trust.yaml"
PREFERENCES_FILE = "preferences.yaml"
STAFF_DIR = "staff.d"  # a staffer's staff file, <session ID>.yaml, written by claudestra
DISMISSED_DIR = "staff-dismissed.d"  # a dismissed staffer's staff file, as it was; rehiring moves it back
OPEN_ITEMS_DIR = "open-items.d"  # a manager's open items, <session ID>.yaml

# --- trust.yaml ----------------------------------------------------------------------------------------------------


def _q(v: object) -> str:
    """A scalar as YAML writes it, quoted only where it has to be."""
    s = yaml.safe_dump(v, default_flow_style=True, allow_unicode=True, width=10_000).strip()
    return s[:-4].rstrip() if s.endswith("\n...") else s.removesuffix("...").rstrip()


def _flow(values: list[str]) -> str:
    return f"[{', '.join(_q(v) for v in values)}]"


def trust_text(data: dict[str, Any], comment: Comment) -> str:
    """trust.yaml's body, with what `comment` gives for each session ID (its name) after it, and for each rule in
    `permissions`, by the rule's name (what it covers and its default), above it."""

    def said(key: str) -> str:
        return (comment(key) or "").replace("\n", " ").strip()

    def named(sid: str) -> str:
        return f" # {name}" if (name := said(sid)) else ""

    out = [f"version: {data['version']}", ""]
    if machines := data.get("machines"):
        out.append("machines:")
        for host, mc in machines.items():
            out.append(f"  {_q(str(host))}:")
            out.append(f"    home: {_q(mc['home'])}")
            out.append(f"    machine_id: {_q(mc['machine_id'])}")
            if mc.get("ssh"):
                out.append(f"    ssh: {_q(mc['ssh'])}")
            if mc.get("autostart"):
                out.append("    autostart:")
                out += [f"      - {sid}{named(sid)}" for sid in mc["autostart"]]
            if mc.get("protected"):
                out.append("    protected:")
                for e in mc["protected"]:
                    out.append(f"      - folder: {_q(e['folder'])}")
                    out.append(f"        tags: {_flow(e['tags'])}")
        out.append("")
    if sessions := data.get("sessions"):
        out.append("sessions:")
        for sid, entry in sessions.items():
            out.append(f"  {sid}:{named(sid)}")
            if entry.get("scope"):
                out.append(f"    scope: {_q(entry['scope'])}")
            if entry.get("tags"):
                out.append(f"    tags: {_flow(entry['tags'])}")
        out.append("")
    if permissions := data.get("permissions"):
        out += [*PERMISSIONS_NOTE, "permissions:"]
        for command, entry in permissions.items():
            out += _rule(command, entry, said(str(RuleName(command))), "  ")
            if cases := entry.get("cases"):
                out.append("    cases:")
                for case, departures in cases.items():
                    out += _rule(case, departures, said(str(RuleName(command, case))), "      ")
    return "\n".join(out).rstrip() + "\n"


DEPARTURES = ("allow", "deny")


def _rule(key: str, entry: dict[str, Any], note: str | None, indent: str) -> list[str]:
    """A rule's departures under its key, below the comment that says what the rule covers and its default."""
    return [
        *([f"{indent}# {note}"] if note else []),
        f"{indent}{_q(key)}:",
        *(f"{indent}  {k}: {_flow(entry[k])}" for k in DEPARTURES if entry.get(k)),
    ]


def _names(named: list[tuple[str, str]]) -> list[str]:
    width = max(len(name) for name, _ in named)
    return [f"#   {name:<{width}}  {meaning}" for name, meaning in named]


# What the `permissions` section is, written above it for whoever reads the file.
PERMISSIONS_NOTE = [
    "# Who may run what, where the user has changed it. Each command has a default rule, which `claudestra",
    "# permissions list` shows; this section holds only the differences. Under a command, `allow` lists who may",
    "# run it besides its default, and `deny` who may not although the default lets them. Under its `cases`, each",
    "# case of the command that has a rule of its own holds the same for that rule. The user may run everything,",
    "# always.",
    "#",
    "# For a command on a session, who is the caller's relation to that session:",
    *_names([(r.value, r.meaning) for r in Relation.named() if r is not Relation.USER]),
    "# For any other command, who is the kind of caller:",
    *_names([(k.slug, k.meaning) for k in Kind if k is not Kind.HUMAN]),
]


TRUST = ConfigFile(
    layout=layouts.TRUST,
    model=schema.Trust,
    header=(
        "# Written by claudestra; change it with its commands (`staff scope`, `staff autostart`, `tags`, `machine`,\n"
        "# `permissions`). Every comment is regenerated on every change: the one after a session ID is that session's\n"
        "# name.\n"
        "\n"
    ),
    wording=schema.TRUST_WORDING,
    entry=schema.in_section,
    dump=trust_text,
)

# --- the staff files -----------------------------------------------------------------------------------------------

STAFF = ConfigFile(
    layout=layouts.STAFF,
    model=schema.StaffEntry,
    header="# Written by `claudestra staff hire`; claudestra changes it, as rename, move, fix-name and describe do.\n",
    wording=schema.STAFF_WORDING,
    misplaced=schema.NOT_A_STAFFERS,
    keeps_comments=True,  # a staff file claudestra did not write keeps its own until `config migrate` rewrites it
    label=in_its_folder,
)

# --- preferences.yaml ----------------------------------------------------------------------------------------------

PREFERENCES = ConfigFile(
    layout=layouts.PREFERENCES,
    model=preferences.MODEL,
    header="# The user's preferences for claudestra; written by `claudestra setup` and `claudestra preferences set`.\n",
    wording={
        key: f"{{given!r}}, but it {pref.takes}, so it reads as not chosen"
        for key, pref in preferences.PREFERENCES.items()
    },
    entry=lambda loc: loc[:1],
    unknown="is not a preference",
    unreadable="{label} cannot be read ({reason})",
    mends=True,  # a value that does not read is as good as not chosen, and setting a preference writes the rest
    dump=lambda data, comment: yaml.safe_dump(data, sort_keys=False),
)

# --- the open items ------------------------------------------------------------------------------------------------

OPEN_ITEMS = ConfigFile(
    layout=layouts.OPEN_ITEMS,
    model=schema.OpenItems,
    header="# Written by `claudestra open-items`; change it with that command.\n",
    wording=schema.OPEN_ITEMS_WORDING,
    whole=True,
    label=in_its_folder,
)

# --- a trash entry's manifest --------------------------------------------------------------------------------------

MANIFEST = ConfigFile(
    layout=layouts.MANIFEST,
    model=schema.Manifest,
    whole=True,
    label=in_its_folder,
    load=json.loads,
    dump=lambda data, comment: json.dumps(data, indent=2),
)

# --- the config folder ---------------------------------------------------------------------------------------------


def _named_by_a_session(folder: Path) -> list[Path]:
    return sorted(f for f in folder.glob("*.yaml") if UUID.match(f.stem))


def files(config: Path) -> list[tuple[ConfigFile, Path]]:
    """Every file in the config folder that claudestra keeps in a layout, with its kind: what `config migrate`
    brings up to date and `config check` reads."""
    singles = [(TRUST, config / TRUST_FILE), (PREFERENCES, config / PREFERENCES_FILE)]
    return (
        [(kind, path) for kind, path in singles if path.is_file()]
        + [(STAFF, f) for f in _named_by_a_session(config / STAFF_DIR)]
        + [(OPEN_ITEMS, f) for f in _named_by_a_session(config / OPEN_ITEMS_DIR)]
    )


def load(host: str, home: Path, config: Path) -> Trust:
    """trust.yaml and the staff files, as read on the machine `host` with the home folder `home`. What does not
    read is reported in the result's errors, and costs only its own entry."""
    errors: list[str] = []
    warnings: list[str] = []
    trust_file = config / TRUST_FILE
    scopes: dict[str, Scope] = {}
    protected: list[Protection] = []
    protected_raw: dict[str, list[tuple[str, frozenset[Tag]]]] = {}
    machines: dict[str, MachineConf] = {}
    permissions: dict[RuleName, schema.Permission] = {}
    session_tags: dict[str, frozenset[Tag]] = {}
    if trust_file.is_file():
        read = TRUST.read(trust_file)
        errors += read.errors
        if (said := read.value) is not None:
            for sid, entry in said.sessions.items():
                if entry.scope:
                    scopes[sid] = entry.scope
                if entry.tags:
                    session_tags[sid] = frozenset(entry.tags)
            for h, mc in said.machines.items():
                folders = [(p.folder, frozenset(p.tags)) for p in mc.protected]
                machines[h.lower()] = MachineConf(
                    hostname=h, home=Path(mc.home), ssh=mc.ssh, machine_id=mc.machine_id, autostart=list(mc.autostart)
                )
                protected_raw[h] = folders
                if h.lower() == host.lower():
                    protected = [Protection(expand(f, home), f, tags) for f, tags in folders]
            permissions = schema.rules_of(said.permissions)
    else:
        warnings.append(f"no {trust_file}: no session may act on another; the user can, from a terminal")

    staff: list[StaffFile] = []
    for f in sorted((config / STAFF_DIR).glob("*.yaml")):
        # A staff file is named by its session's full ID, which is the only place the ID is given.
        if not UUID.match(f.stem):
            errors.append(f"{STAFF.label(f)}: a staff file is named by its session's full ID, <session ID>.yaml")
            continue
        entry = STAFF.read(f)
        errors += entry.errors
        if entry.value is not None:
            staff.append(StaffFile(**dict(entry.value), file=f, host=host, home=home))

    for v in sorted({a.name for a in staff if [b.name for b in staff].count(a.name) > 1}):
        errors.append(f"{STAFF_DIR}/: name {v!r} is described by more than one staff file")
    # Only the names of dismissed staff files are read: a scope is the grant of a staffer's authority, so
    # one whose staffer is neither on the staff nor dismissed is an error, and one that is dismissed waits.
    dismissed = {f.stem for f in (config / DISMISSED_DIR).glob("*.yaml") if UUID.match(f.stem)}
    on_staff = {a.session for a in staff}
    for sid in sorted(on_staff & dismissed):
        errors.append(f"{DISMISSED_DIR}/{sid}.yaml: {sid} is on the staff and dismissed at once")
    for sid, scope in scopes.items():
        if sid not in on_staff and sid not in dismissed:
            errors.append(f"trust.yaml: {sid} has {scope} scope but no staff file; hire it, or revoke the scope")
    return Trust(
        scopes=scopes,
        protected=protected,
        protected_raw=protected_raw,
        staff=staff,
        machines=machines,
        trust_file=trust_file,
        errors=errors,
        warnings=warnings,
        dismissed=dismissed,
        permissions=permissions,
        session_tags=session_tags,
        host=host,
    )
