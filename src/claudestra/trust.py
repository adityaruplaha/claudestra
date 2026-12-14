"""What trust.yaml and staff.d/ say, once read (docs/architecture.md §6): who may act on which session, and who
answers to whom.

trust.yaml is the user's, written through claudestra's commands. The staff files in staff.d/ are claudestra's,
written by `claudestra staff hire` and changed by rename, move, fix-name and describe; a dismissed staffer's waits in
staff-dismissed.d/. Trust never comes from a staff file except through the folder check in caller.py.
Each is named by its session's full ID. config.py reads the files into the `Trust` here.
"""

from __future__ import annotations

import os
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import Field

from . import schema
from .portable import slug
from .vocabulary import RuleName, Scope, Tag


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


class StaffFile(schema.StaffEntry):
    """A staffer's staff file as it was read: what it says, and where it was read, which it does not say itself."""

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
    # What differs from the built-in permission rules, by the rule's name (docs/design.md §4)
    permissions: dict[RuleName, schema.Permission] = field(default_factory=dict)
    session_tags: dict[str, frozenset[Tag]] = field(default_factory=dict)  # session ID -> its own tags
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

    def own_tags(self, target: Path | str, host: str) -> frozenset[Tag]:
        """The tags a session (its ID) or a folder on machine `host` (a Path) carries itself, as written."""
        if isinstance(target, str):
            return self.session_tags.get(target, frozenset())
        mc = self.machines.get(host.lower())
        if mc is None:
            return frozenset()
        written = tilde(target, mc.home)
        return next(
            (tags for folder, tags in self.protected_raw.get(mc.hostname, []) if folder == written), frozenset()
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
