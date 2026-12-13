"""trust.yaml and staff.d/ (docs/architecture.md §6): who may act on which session.

trust.yaml is the user's, written through claudestra's commands. The staff files in staff.d/ are claudestra's,
written by `claudestra staff hire` and changed by rename, move, fix-name and describe; a dismissed staffer's waits in
staff-dismissed.d/. Trust never comes from a staff file except through the folder check in caller.py.
Each is named by its session's full ID.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from . import layouts, schema
from .claude_fs import UUID
from .errors import Refused
from .portable import atomic_write_text, slug, xdg
from .vocabulary import Scope, Tag

# trust.yaml's layout version (layouts.py). An older one is read through its steps, and `claudestra config migrate`
# brings it up to date at the user's terminal; a newer one is refused, since this claudestra cannot read it.
VERSION = layouts.TRUST.version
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
    return xdg("XDG_CONFIG_HOME", Path.home(), ".config") / "claudestra"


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


def update_staff_file(file: Path, change: Callable[[dict], None]) -> None:
    """Rewrite the staff file at `file` through `change(raw)`, keeping its leading comment lines, atomically."""
    text = file.read_text()
    raw = yaml.safe_load(text) or {}
    change(raw)
    head = "".join(line for line in text.splitlines(keepends=True) if line.startswith("#"))
    atomic_write_text(file, head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=100))


def set_staff_name(file: Path, name: str) -> None:
    """Change only the `name:` line of the staff file at `file`, so its diff is that one line.

    The rest of the file is left as its staffer wrote it. A staff file with no single top-level
    `name:` line on its own is rewritten whole instead, through update_staff_file.
    """
    text = file.read_text()
    lines = text.splitlines(keepends=True)
    at = [i for i, line in enumerate(lines) if line.startswith("name:")]
    if len(at) == 1:
        # JSON's double-quoted string is also YAML's, escapes included.
        lines[at[0]] = f"name: {json.dumps(name, ensure_ascii=False)}\n"
        new = "".join(lines)
        if (yaml.safe_load(new) or {}).get("name") == name:
            atomic_write_text(file, new)
            return
    update_staff_file(file, lambda raw: raw.__setitem__("name", name))


def set_staff_folder(file: Path, host: str, folder: Path, home: Path) -> None:
    """Set the staffer's folder for `host` (matched without regard to case) in the staff file at `file`."""

    def change(raw: dict) -> None:
        folders = raw.get("folder") or {}
        key = next((h for h in folders if str(h).lower() == host.lower()), host)
        folders[key] = tilde(folder, home)
        raw["folder"] = folders

    update_staff_file(file, change)


class StaffFile(BaseModel):
    """A staffer's staff file, from where it is read to where it is written: what it says (its name, its folder on
    each machine, what it works on, the sessions it had before, and a rotation waiting for its next start), and
    where it was read, which it does not say itself. Its session is the file's name, and its autostart is
    trust.yaml's."""

    model_config = ConfigDict(frozen=True)
    name: schema.Text
    folders: dict[str, str] = Field(default={}, alias="folder")  # every machine's, as written, ~ for its home
    description: schema.Text
    history: list[schema.Rotation] = []  # the sessions it had before, oldest first
    pending_rotation: schema.PendingRotation | None = None  # the rotation its next start carries out
    file: Path = Field(exclude=True)
    host: str = Field(exclude=True)  # the machine it was read on
    home: Path = Field(exclude=True)  # the home folder there

    @property
    def session(self) -> str:
        return self.file.stem

    @property
    def folder(self) -> Path | None:
        """Its folder on the machine it was read on; None if it does not run there."""
        written = next((f for h, f in self.folders.items() if h.lower() == self.host.lower()), None)
        return expand(written, self.home) if written else None

    @property
    def past_sessions(self) -> list[str]:
        return [h.session for h in self.history]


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
    tags: frozenset[Tag]

    def holds(self, folder: Path | None, slug_name: str | None) -> bool:
        """Whether a session filed at `folder`, or under `slug_name`, is under it. Both tests apply: a folder
        could be named to slip past (one that maps to the same slug), and slugs are lossy, so by slug the test
        errs towards holding."""
        if folder is not None and folder.is_relative_to(self.folder):
            return True
        return slug_name is not None and (slug_name == (ps := slug(self.folder)) or slug_name.startswith(ps + "-"))


@dataclass
class Trust:
    scopes: dict[str, Scope]  # session ID -> scope
    protected: list[Protection]  # this host's tagged folders
    protected_raw: dict[str, list[tuple[str, frozenset[Tag]]]]  # every host's, as written: (folder, tags)
    staff: list[StaffFile]
    machines: dict[str, MachineConf]  # by lower-case hostname
    trust_file: Path
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dismissed: set[str] = field(default_factory=set)  # session IDs with a file in staff-dismissed.d/
    # What differs from the built-in permission rules, by verb (docs/design.md §4)
    permissions: dict[str, schema.Permission] = field(default_factory=dict)
    session_tags: dict[str, frozenset[Tag]] = field(default_factory=dict)  # session ID -> its own tags
    version: int = VERSION  # the layout trust.yaml is written in
    host: str = ""  # this machine's hostname, as it was loaded for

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

    def scope(self, sid: str | None) -> Scope | None:
        """The session's scope while it is on the staff. A dismissed staffer keeps its scope in
        trust.yaml, so rehiring it brings the scope back, but holds none while dismissed."""
        return self.scopes.get(sid) if sid and self.staff_file(sid) is not None else None

    # --- the chain of command, by residence ----------------------------------------------------------
    # A staffer answers to managers on the machine it lives on, never to one where it only has a folder. These
    # take `here`, the sessions with a transcript on this machine (the model's), since trust.yaml cannot say.

    def home(self, sf: StaffFile, here: Collection[str]) -> str | None:
        """The machine the staffer lives on: this one where its transcript is here; else the one other machine
        its staff file names, or, naming this one alone, this one (a session just spawned, not yet filed).
        None where its staff file names several other machines and none can be told apart."""
        if sf.session in here:
            return self.host
        others = [str(h) for h in sf.folders if str(h).lower() != self.host.lower()]
        if len(others) == 1:
            return others[0]
        return self.host if not others and sf.folders else None

    def resident(self, sf: StaffFile, here: Collection[str], host: str | None = None) -> bool:
        """Whether the staffer lives on `host`, this machine by default."""
        home = self.home(sf, here)
        return home is not None and home.lower() == (host or self.host).lower()

    def folder_on(self, sf: StaffFile, host: str) -> Path | None:
        """The staffer's folder on `host`, with ~ read as that machine's home; None where it has none there, or
        trust.yaml does not give that machine's home."""
        if host.lower() == self.host.lower():
            return sf.folder
        written = next((f for h, f in sf.folders.items() if str(h).lower() == host.lower()), None)
        machine = self.machines.get(host.lower())
        return expand(written, machine.home) if written and machine else None

    def device_managers(self, here: Collection[str], host: str | None = None) -> list[StaffFile]:
        """The device-scope staffers that live on `host`, this machine by default."""
        return [m for m in self.staff if self.scope(m.session) == Scope.DEVICE and self.resident(m, here, host)]

    def managers_of(
        self, folder: Path, here: Collection[str], but: str | None = None, host: str | None = None
    ) -> list[StaffFile]:
        """The folder-scope staffers living on `host` (this machine by default) whose folder there holds `folder`,
        other than session `but`."""
        host = host or self.host
        return [
            m
            for m in self.staff
            if m.session != but
            and self.scope(m.session) == Scope.FOLDER
            and self.resident(m, here, host)
            and (mf := self.folder_on(m, host)) is not None
            and folder.is_relative_to(mf)
        ]

    def managers_over(self, sf: StaffFile, here: Collection[str]) -> list[StaffFile]:
        """The managers of a specialist: the folder-scope staffers on the machine it lives on whose folder there
        holds its own. A staffer with a scope has none; it answers to its machine's device scope."""
        host = self.home(sf, here)
        if self.scope(sf.session) is not None or host is None or (folder := self.folder_on(sf, host)) is None:
            return []
        return self.managers_of(folder, here, sf.session, host)

    def boss(self, sf: StaffFile, here: Collection[str]) -> StaffFile | None:
        """The one the staffer answers to: its nearest manager, else the device scope of the machine it lives on;
        None for a device scope, or with neither, which answers to the user."""
        if self.scope(sf.session) == Scope.DEVICE or (host := self.home(sf, here)) is None:
            return None
        if over := self.managers_over(sf, here):
            return max(over, key=lambda m: len(self.folder_on(m, host).parts))  # type: ignore[union-attr]
        return next((d for d in self.device_managers(here, host) if d.session != sf.session), None)

    def managed_by(self, sf: StaffFile, here: Collection[str]) -> str:
        """Who the staffer answers to, in words: its managers, or with none the device scope of the machine it
        lives on."""
        if self.scope(sf.session) == Scope.DEVICE:
            return "the user"
        if ms := self.managers_over(sf, here):
            return ", ".join(m.name for m in ms)
        host = self.home(sf, here)
        ds = [m.name for m in self.device_managers(here, host) if m.session != sf.session] if host else []
        if ds:
            return ", ".join(ds) + " (device scope)"
        where = "this machine" if host is not None and host.lower() == self.host.lower() else host or "its machine"
        return f"the user (no device-scope manager on {where})"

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
    ) -> frozenset[Tag]:
        """A session's tags (docs/architecture.md §6.3): its own, and those of every tagged folder it is filed under,
        on this machine or, with `protected`, on another."""
        out: set[Tag] = set(self.session_tags.get(sid, ())) if sid else set()
        for p in self.protected if protected is None else protected:
            if p.holds(folder, slug_name):
                out |= p.tags
        return frozenset(out)

    def tagged_folders(
        self, tag: Tag, folder: Path | None, slug_name: str | None, sid: str | None = None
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
    scopes: dict[str, Scope] = {}
    protected: list[Protection] = []
    protected_raw: dict[str, list[tuple[str, frozenset[Tag]]]] = {}
    machines: dict[str, MachineConf] = {}
    permissions: dict[str, schema.Permission] = {}
    session_tags: dict[str, frozenset[Tag]] = {}
    version = VERSION
    if trust_file.is_file():
        raw = _load_yaml(trust_file, "trust.yaml", errors)
        try:
            version = layouts.TRUST.version_of(raw)
            raw, _ = layouts.TRUST.upgrade(raw)  # an older layout is read as the current one, in memory
        except Refused as e:
            errors.append(str(e))
            raw = None
        if raw is not None and (
            read := schema.read(schema.Trust, raw, "trust.yaml", errors, schema.TRUST_WORDING, schema.in_section)
        ):
            for sid, entry in read.sessions.items():
                if entry.scope:
                    scopes[sid] = entry.scope
                if entry.tags:
                    session_tags[sid] = frozenset(entry.tags)
            for h, mc in read.machines.items():
                folders = [(p.folder, frozenset(p.tags)) for p in mc.protected]
                machines[h.lower()] = MachineConf(
                    hostname=h, home=Path(mc.home), ssh=mc.ssh, machine_id=mc.machine_id, autostart=list(mc.autostart)
                )
                protected_raw[h] = folders
                if h.lower() == host.lower():
                    protected = [Protection(expand(f, home), f, tags) for f, tags in folders]
            permissions = dict(read.permissions)
    else:
        warnings.append(f"no {trust_file}: no session may act on another; the user can, from a terminal")

    staff: list[StaffFile] = []
    for f in sorted((config / STAFF).glob("*.yaml")):
        where = f"{STAFF}/{f.name}"
        raw = _load_yaml(f, where, errors)
        # A staff file is named by its session's full ID, which is the only place the ID is given.
        if not UUID.match(f.stem):
            errors.append(f"{where}: a staff file is named by its session's full ID, <session ID>.yaml")
            continue
        for key, why in schema.NOT_A_STAFFERS.items():
            if key in raw:
                errors.append(f"{where}: {why}")
        try:
            own, _ = layouts.STAFF.upgrade(raw, where)
        except Refused as e:
            errors.append(str(e))
            continue
        own = {k: v for k, v in own.items() if k not in schema.NOT_A_STAFFERS and k != "version"}
        own |= {"file": f, "host": host, "home": home}  # where it is read, which it does not say itself
        if (sf := schema.read(StaffFile, own, where, errors, schema.STAFF_WORDING, lambda loc: ())) is not None:
            staff.append(sf)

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
        version=version,
        host=host,
    )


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
