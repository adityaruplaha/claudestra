"""trust.yaml and staff.d/ (docs/architecture.md §6): who may act on which session.

trust.yaml is the user's, written through `claudestra trust`. The staff files in staff.d/ are claudestra's,
written by `claudestra staff hire` and changed by rename, move, fix-name and describe; a dismissed staffer's waits in
staff-dismissed.d/. Trust never comes from a staff file except through the folder check in caller.py.
Each is named by its session's full ID.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .claude_fs import UUID
from .portable import atomic_write_text, slug

SCOPES = ("device", "folder")
# trust.yaml's layout version (docs/architecture.md §6.1). An older one is read, and `claudestra trust migrate` brings it
# up to date at the user's terminal; a newer one is refused, since this claudestra cannot read it.
VERSION = 2
# What a tag on a folder or a session refuses (docs/design.md §5). A session's tags are its own and its folders'.
TAGS = {
    "machine-bound": "never sent or fetched to another machine",
    "folder-bound": "never moved out of its folder, nor to another machine",
    "no-trash": "trashed only by the user",
    "no-purge": "its trash entry is deleted only when named",
}
LEAVES_MACHINE = frozenset({"machine-bound", "folder-bound"})
V1_PROTECTED = frozenset({"folder-bound", "no-trash"})  # what a protected folder meant in version 1
STAFF = "staff.d"  # a staffer's staff file, <session ID>.yaml, written by claudestra
DISMISSED = "staff-dismissed.d"  # a dismissed staffer's staff file, as it was; rehiring moves it back
STAFF_HEADER = (
    "# Written by `claudestra staff hire`; claudestra changes it, as rename, move, fix-name and describe do.\n"
)
CONFIG_ENV = "CLAUDESTRA_CONFIG"  # overrides where the config is; honoured for the user only, as --config is


def config_dir() -> Path:
    """Where trust.yaml and staff.d/ are: $CLAUDESTRA_CONFIG, or $XDG_CONFIG_HOME/claudestra."""
    if p := os.environ.get(CONFIG_ENV):
        return Path(p)
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "claudestra"


def expand(p: str, home: Path) -> Path:
    """A path as written in config, with ~ read as `home` (which may be another machine's)."""
    if p == "~" or p.startswith("~/"):
        p = str(home) + p[1:]
    return Path(os.path.normpath(p))


def tilde(p: str | Path | None, home: Path) -> str:
    """The inverse of expand: a path under `home` written with ~, for config and for display."""
    if p is None:
        return "-"
    s, h = str(p), str(home)
    return "~" + s[len(h) :] if s == h or s.startswith(h + "/") else s


def update_staff_file(sf: StaffFile, change) -> None:
    """Rewrite a staffer's staff file through `change(raw)`, keeping its leading comment lines, atomically."""
    text = sf.file.read_text()
    raw = yaml.safe_load(text) or {}
    change(raw)
    head = "".join(line for line in text.splitlines(keepends=True) if line.startswith("#"))
    atomic_write_text(sf.file, head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=100))


def set_staff_name(sf: StaffFile, name: str) -> None:
    """Change only the `name:` line of a staffer's staff file, so its diff is that one line.

    The rest of the file is left as its staffer wrote it. A staff file with no single top-level
    `name:` line on its own is rewritten whole instead, through update_staff_file.
    """
    text = sf.file.read_text()
    lines = text.splitlines(keepends=True)
    at = [i for i, line in enumerate(lines) if line.startswith("name:")]
    if len(at) == 1:
        # JSON's double-quoted string is also YAML's, escapes included.
        lines[at[0]] = f"name: {json.dumps(name, ensure_ascii=False)}\n"
        new = "".join(lines)
        if (yaml.safe_load(new) or {}).get("name") == name:
            atomic_write_text(sf.file, new)
            return
    update_staff_file(sf, lambda raw: raw.__setitem__("name", name))


def set_staff_folder(sf: StaffFile, host: str, folder: Path, home: Path) -> None:
    """Set the staffer's folder for `host` (matched without regard to case) in its staff file."""

    def change(raw: dict) -> None:
        folders = raw.get("folder") or {}
        key = next((h for h in folders if str(h).lower() == host.lower()), host)
        folders[key] = tilde(folder, home)
        raw["folder"] = folders

    update_staff_file(sf, change)


@dataclass
class StaffFile:
    """A staff file as read: what a staffer says about itself, with its folder on this host."""

    file: Path
    name: str
    session: str
    folder: Path | None  # on this host; None if it does not run here
    folders: dict[str, str]  # every host's, as written
    description: str
    history: list[dict] = field(
        default_factory=list
    )  # the sessions it had before, oldest first: session, rotated, reason

    @property
    def past_sessions(self) -> list[str]:
        return [h["session"] for h in self.history]


@dataclass
class MachineConf:
    """A machine as trust.yaml describes it. One with an ssh address accepts connections; one
    without accepts none, and only it can start a transfer with the other."""

    hostname: str
    home: Path
    ssh: str | None
    machine_id: str | None
    autostart: list[str]  # session IDs of this machine's managers, which its login unit starts


@dataclass(frozen=True)
class Protection:
    """A tagged folder: its tags hold for every session filed in it or below it."""

    folder: Path  # with ~ read as its machine's home
    written: str  # as trust.yaml writes it
    tags: frozenset[str]

    def holds(self, folder: Path | None, slug_name: str | None) -> bool:
        """Whether a session filed at `folder`, or under `slug_name`, is under it. Both tests apply: a folder
        could be named to slip past (one that maps to the same slug), and slugs are lossy, so by slug the test
        errs towards holding."""
        if folder is not None and folder.is_relative_to(self.folder):
            return True
        return slug_name is not None and (slug_name == (ps := slug(self.folder)) or slug_name.startswith(ps + "-"))


@dataclass
class Trust:
    scopes: dict[str, str]  # session ID -> scope
    protected: list[Protection]  # this host's tagged folders
    protected_raw: dict[str, list[tuple[str, frozenset[str]]]]  # every host's, as written: (folder, tags)
    staff: list[StaffFile]
    machines: dict[str, MachineConf]  # by lower-case hostname
    trust_file: Path
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dismissed: set[str] = field(default_factory=set)  # session IDs with a file in staff-dismissed.d/
    # What differs from the built-in permission rules: verb -> {"allow": [...], "deny": [...]} (docs/design.md §4)
    permissions: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    session_tags: dict[str, frozenset[str]] = field(default_factory=dict)  # session ID -> its own tags
    version: int = VERSION  # the layout trust.yaml is written in

    @property
    def config(self) -> Path:
        """The config folder: trust.yaml, staff.d/ and staff-dismissed.d/."""
        return self.trust_file.parent

    def autostart(self, host: str) -> list[str]:
        """The managers trust.yaml says start at login on this machine."""
        m = self.machines.get(host.lower())
        return list(m.autostart) if m else []

    def named(self, name: str) -> StaffFile | None:
        return next((a for a in self.staff if a.name == name), None)

    def staff_file(self, sid: str | None) -> StaffFile | None:
        return next((a for a in self.staff if sid and a.session == sid), None)

    def staffer_now(self, sid: str | None) -> StaffFile | None:
        """The staffer a session ID stands for now: its own staff file, or the one that names it in its history,
        so an ID written before a `staff rotate` still reaches the staffer."""
        return self.staff_file(sid) or next((a for a in self.staff if sid and sid in a.past_sessions), None)

    def scope(self, sid: str | None) -> str | None:
        """The session's scope while it is on the staff. A dismissed staffer keeps its scope in
        trust.yaml, so rehiring it brings the scope back, but holds none while dismissed."""
        return self.scopes.get(sid) if sid and self.staff_file(sid) is not None else None

    def device_managers(self) -> list[StaffFile]:
        """The device-scope staffers that run on this host."""
        return [m for m in self.staff if self.scope(m.session) == "device" and m.folder is not None]

    def managed_by(self, sf: StaffFile) -> str:
        """Who the staffer answers to: its folder's managers, or with none, this host's device scope."""
        if self.scope(sf.session) == "device":
            return "the user"
        if self.scope(sf.session) is None and (ms := self.managers_over(sf)):
            return ", ".join(m.name for m in ms)
        ds = [m.name for m in self.device_managers() if m.session != sf.session]
        return (", ".join(ds) + " (device scope)") if ds else "the user (no device-scope manager on this machine)"

    def managers_over(self, sf: StaffFile) -> list[StaffFile]:
        """The folder-scope staffers on this host whose folder holds the staffer's: its managers."""
        return self.managers_of(sf.folder, sf.session) if sf.folder is not None else []

    def managers_of(self, folder: Path, but: str | None = None) -> list[StaffFile]:
        """The folder-scope staffers on this host whose folder holds `folder`, other than session `but`."""
        return [
            m
            for m in self.staff
            if m.session != but
            and self.scope(m.session) == "folder"
            and m.folder is not None
            and folder.is_relative_to(m.folder)
        ]

    def protected_for(self, host: str, home: Path) -> list[Protection]:
        """Another machine's tagged folders, with ~ read as that machine's home."""
        return next(
            (
                [Protection(expand(f, home), f, tags) for f, tags in v]
                for h, v in self.protected_raw.items()
                if h.lower() == host.lower()
            ),
            [],
        )

    def tags(
        self,
        folder: Path | None = None,
        slug_name: str | None = None,
        sid: str | None = None,
        protected: list[Protection] | None = None,
    ) -> frozenset[str]:
        """A session's tags (docs/architecture.md §6.3): its own, and those of every tagged folder it is filed under,
        on this machine or, with `protected`, on another."""
        out = set(self.session_tags.get(sid, ())) if sid else set()
        for p in self.protected if protected is None else protected:
            if p.holds(folder, slug_name):
                out |= p.tags
        return frozenset(out)

    def tagged_folders(
        self, tag: str, folder: Path | None, slug_name: str | None, sid: str | None = None
    ) -> list[Path]:
        """The folders a tag holds a session to: each tagged folder it is under that carries the tag, and its
        own folder where the session itself carries it."""
        out = [p.folder for p in self.protected if tag in p.tags and p.holds(folder, slug_name)]
        if sid and tag in self.session_tags.get(sid, ()) and folder is not None:
            out.append(folder)
        return out


def _load_yaml(path: Path, label: str, errors: list[str]) -> dict:
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        errors.append(f"{label}: {e}")
        return {}
    if data is None:
        return {}
    if not isinstance(data, dict):
        errors.append(f"{label}: must be a mapping")
        return {}
    return data


def load(host: str, home: Path, config: Path | None = None) -> Trust:
    config = config or config_dir()
    errors: list[str] = []
    warnings: list[str] = []
    trust_file = config / "trust.yaml"
    scopes: dict[str, str] = {}
    protected: list[Protection] = []
    protected_raw: dict[str, list[tuple[str, frozenset[str]]]] = {}
    machines: dict[str, MachineConf] = {}
    permissions: dict[str, dict[str, list[str]]] = {}
    session_tags: dict[str, frozenset[str]] = {}
    version = VERSION
    if trust_file.is_file():
        raw = _load_yaml(trust_file, "trust.yaml", errors)
        version = raw.get("version", 1)
        if not isinstance(version, int) or not 1 <= version <= VERSION:
            errors.append(
                f"trust.yaml is version {version}, and this claudestra reads up to version {VERSION}; update claudestra"
            )
            raw = {}
        for sid, entry in (raw.get("sessions") or {}).items():
            keys = {"scope"} if version == 1 else {"scope", "tags"}
            scope = entry.get("scope") if isinstance(entry, dict) else None
            tags = _tags(entry.get("tags") if isinstance(entry, dict) else None, f"trust.yaml: {sid}", errors)
            if not UUID.match(str(sid)) or not isinstance(entry, dict) or scope not in (*SCOPES, None):
                errors.append(f"trust.yaml: {sid}: must be a session ID, with scope: {' or '.join(SCOPES)}")
                continue
            if set(entry) - keys or not (scope or tags):
                errors.append(
                    f"trust.yaml: {sid}: give its scope"
                    + (" or its tags" if version > 1 else "")
                    + "; folders come from the session's staff file"
                )
                continue
            if scope:
                scopes[str(sid)] = scope
            if tags:
                session_tags[str(sid)] = tags
        for h, mc in (raw.get("machines") or {}).items():
            if (
                not isinstance(mc, dict)
                or not isinstance(mc.get("home"), str)
                or not isinstance(mc.get("machine_id"), str)
                or set(mc) - {"home", "machine_id", "ssh", "autostart", "protected"}
            ):
                errors.append(
                    f"trust.yaml: machines: {h}: must have home and machine_id, ssh only if it accepts connections, autostart as a list of session IDs, and protected as a list of folders"
                )
                continue
            autostart = mc.get("autostart") or []
            if not isinstance(autostart, list) or not all(isinstance(x, str) and UUID.match(x) for x in autostart):
                errors.append(f"trust.yaml: machines: {h}: autostart must be a list of session IDs")
                autostart = []
            folders = _protected(mc.get("protected"), version, f"trust.yaml: machines: {h}", errors)
            machines[str(h).lower()] = MachineConf(
                str(h),
                Path(mc["home"]),
                mc.get("ssh") if isinstance(mc.get("ssh"), str) else None,
                mc["machine_id"],
                list(autostart),
            )
            protected_raw[str(h)] = folders
            if str(h).lower() == host.lower():
                protected = [Protection(expand(f, home), f, tags) for f, tags in folders]
        permissions = _permissions(raw.get("permissions"), errors)
        if version == 1 and "trust protect" in permissions:  # renamed in version 2
            permissions["trust tag"] = permissions.pop("trust protect")
        known = {"version", "sessions", "machines", "permissions"}
        if set(raw) - known:
            errors.append(f"trust.yaml: unknown keys {sorted(set(raw) - known)}")
    else:
        warnings.append(f"no {trust_file}: no session may act on another; the user can, from a terminal")

    staff = []
    for f in sorted((config / "staff.d").glob("*.yaml")):
        where = f"staff.d/{f.name}"
        raw = _load_yaml(f, where, errors)
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{where}: name must be a non-empty string")
            continue
        # A staff file is named by its session's full ID, which is the only place the ID is given.
        if not UUID.match(f.stem):
            errors.append(f"{where}: a staff file is named by its session's full ID, <session ID>.yaml")
            continue
        sid = f.stem
        if "session" in raw:
            errors.append(f"{where}: the session is the file name; drop the session key")
        folders = raw.get("folder") or {}
        if not isinstance(folders, dict) or not all(isinstance(v, str) for v in folders.values()):
            errors.append(f"{where}: folder must map hostnames to paths")
            folders = {}
        folder = next((v for h, v in folders.items() if str(h).lower() == host.lower()), None)
        if "autostart" in raw:
            errors.append(f"{where}: autostart is not a staffer's to set; it is under each machine in trust.yaml")
        history = raw.get("history") or []
        if not isinstance(history, list) or not all(
            isinstance(h, dict) and UUID.match(str(h.get("session", ""))) for h in history
        ):
            errors.append(f"{where}: history must be a list of the sessions it had, each with its session ID")
            history = []
        desc = raw.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"{where}: description must say what the staffer works on")
            desc = ""
        staff.append(
            StaffFile(
                f,
                name.strip(),
                sid,
                expand(folder, home) if folder else None,
                {str(h): v for h, v in folders.items()},
                desc.strip(),
                [{k: str(v) for k, v in h.items() if k in ("session", "rotated", "reason")} for h in history],
            )
        )

    for label, values in (("name", [a.name for a in staff]),):
        for v in sorted({v for v in values if values.count(v) > 1}):
            errors.append(f"staff.d/: {label} {v!r} is described by more than one staff file")
    # Only the names of dismissed staff files are read: a scope is the grant of a staffer's authority, so
    # one whose staffer is neither on the staff nor dismissed is an error, and one that is dismissed waits.
    dismissed = {f.stem for f in (config / DISMISSED).glob("*.yaml") if UUID.match(f.stem)}
    on_staff = {a.session for a in staff}
    for sid in sorted(on_staff & dismissed):
        errors.append(f"{DISMISSED}/{sid}.yaml: {sid} is on the staff and dismissed at once")
    for sid, scope in scopes.items():
        if sid not in on_staff and sid not in dismissed:
            errors.append(f"trust.yaml: {sid} has {scope} scope but no staff file; hire it, or revoke the scope")
    return Trust(
        scopes,
        protected,
        protected_raw,
        staff,
        machines,
        trust_file,
        errors,
        warnings,
        dismissed,
        permissions,
        session_tags,
        version,
    )


def _tags(raw, where: str, errors: list[str]) -> frozenset[str]:
    """A list of tags as written, each one claudestra knows."""
    if raw is None:
        return frozenset()
    if not isinstance(raw, list) or not raw or not all(isinstance(t, str) and t in TAGS for t in raw):
        errors.append(f"{where}: tags must be a list of one or more of {', '.join(TAGS)}")
        return frozenset()
    return frozenset(raw)


def _protected(raw, version: int, where: str, errors: list[str]) -> list[tuple[str, frozenset[str]]]:
    """A machine's tagged folders, as (folder, tags): in version 1 a list of folders, each meaning what
    protection meant then; from version 2, a list of `folder` and `tags`."""
    if raw is None:
        return []
    if version == 1:
        if not isinstance(raw, list) or not all(isinstance(f, str) for f in raw):
            errors.append(f"{where}: protected must be a list of folders")
            return []
        return [(f, V1_PROTECTED) for f in raw]
    out = []
    if not isinstance(raw, list):
        raw = [None]
    for e in raw:
        if not isinstance(e, dict) or set(e) != {"folder", "tags"} or not isinstance(e["folder"], str):
            errors.append(f"{where}: protected must be a list of entries, each with a folder and its tags")
            continue
        if tags := _tags(e["tags"], f"{where}: {e['folder']}", errors):
            out.append((e["folder"], tags))
    return out


def _permissions(raw, errors: list[str]) -> dict[str, dict[str, list[str]]]:
    """trust.yaml's `permissions`, as written: each verb's `allow` and `deny`, lists of relations or kinds.
    Whether each verb and relation is one claudestra knows is `claudestra check`'s to say."""
    if raw is None:
        return {}
    shape = "trust.yaml: permissions: must map each action to allow and deny, each a list of relations"
    if not isinstance(raw, dict):
        errors.append(shape)
        return {}
    out: dict[str, dict[str, list[str]]] = {}
    for verb, entry in raw.items():
        if (
            not isinstance(entry, dict)
            or set(entry) - {"allow", "deny"}
            or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in entry.values())
        ):
            errors.append(f"{shape} ({verb})")
            continue
        out[str(verb)] = {k: list(v) for k, v in entry.items() if v}
    return out


def machine_problem(hostname: str, machine_id: str | None, machines: dict[str, MachineConf]) -> str | None:
    """Why this machine is not the one trust.yaml describes under its hostname, if it is not."""
    conf = machines.get(hostname.lower())
    if conf is None:
        return f"{hostname} is not under machines in trust.yaml"
    if conf.machine_id is None:
        return f"trust.yaml gives no machine_id for {hostname}"
    if conf.machine_id != machine_id:
        return f"{hostname}'s derived machine ID is {machine_id}, not the {conf.machine_id} trust.yaml gives"
    return None
