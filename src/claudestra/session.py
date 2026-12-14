"""A session, by its ID, and a staffer, a session on the staff (docs/architecture.md §4).

The ID is all either holds, since it is the only thing about a session that never changes. Everything
else is read from the context's model when asked, so a session read before the lock is read afresh
after `Context.refresh()`. The actions on it are the classes of `actions/`, which take it as their object.
"""

from __future__ import annotations

from pathlib import Path

from . import portable
from .context import Context
from .errors import NoMatch, Refused
from .model import Job, Run, SessionRecord, Stores, stores
from .runners import Launch
from .runners.tmux import Window
from .trust import StaffFile
from .vocabulary import Scope, Tag


class Session:
    def __init__(self, session_id: str):
        self.id = session_id

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Session) and other.id == self.id

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return f"Session({self.id!r})"

    @classmethod
    def find(cls, ref: str) -> Session:
        """Any session, by a full ID, an 8+ character prefix, a bridge ID, a job's short ID, its title, or a
        staffer's name. Always a plain Session, for callers that do not care whether it is on the staff; one that
        does asks `on_staff`, and one that needs a staffer calls `Staffer.find` instead."""
        trust = Context.current().trust
        if (sf := trust.named(ref)) is not None or (sf := trust.staff_file(ref.strip().lower())) is not None:
            return Session(sf.session)  # a staffer whose session may be on another machine
        hits = [Session(r.session_id) for r in Context.current().model.resolve(ref)]
        if not hits:
            raise NoMatch(f"no session matches {ref!r}")
        if len(hits) > 1:
            raise NoMatch(f"{ref!r} matches {len(hits)} sessions: " + ", ".join(f"{s.id} ({s.name})" for s in hits))
        return hits[0]

    # --- what it is, read now ---------------------------------------------------------------

    @property
    def record(self) -> SessionRecord | None:
        """This machine's record of it, or None where it has no transcript here."""
        return Context.current().model.sessions.get(self.id)

    @property
    def here(self) -> bool:
        return self.record is not None

    def _get(self, attr: str, default):
        r = self.record
        return getattr(r, attr) if r is not None else default

    @property
    def name(self) -> str | None:
        return self._get("name", None)

    @property
    def names(self) -> list[str]:
        return self._get("names", [])

    @property
    def homes(self) -> list[str]:
        return self._get("homes", [])

    @property
    def folder(self) -> Path | None:
        return self._get("folder", None)

    @property
    def runs(self) -> list[Run]:
        return self._get("runs", [])

    @property
    def jobs(self) -> list[Job]:
        return self._get("jobs", [])

    @property
    def state(self) -> str:
        r = self.record
        return r.state if r is not None else "not on this machine"

    @property
    def mtime(self) -> float:
        return self._get("mtime", 0.0)

    @property
    def transcript(self) -> Path | None:
        homes = self.homes
        return Context.current().fs.transcript(homes[0], self.id) if len(homes) == 1 else None

    @property
    def running_pid(self) -> int | None:
        """The pid of its live run on this machine, if it is running."""
        c = Context.current()
        return portable.running_pid(c.fs.sessions, c.fs.proc, self.id)

    @property
    def stores(self) -> Stores | None:
        """Every file Claude Code keeps for it on this machine, or None where it has no transcript here."""
        r, c = self.record, Context.current()
        if r is None:
            return None
        meta = c.fs.read_meta(c.fs.transcript(r.homes[0], self.id), self.id) if len(r.homes) == 1 else None
        return stores(c.fs, r, meta.secondary_ids if meta else frozenset())

    @property
    def window(self) -> Window | None:
        """Its window in claudestra's tmux, or None."""
        return Context.current().tmux.window(self.id)

    @property
    def tags(self) -> frozenset[Tag]:
        """Its tags (docs/architecture.md §6.3): its own in trust.yaml, and those of every tagged folder it is under."""
        homes = self.homes
        return Context.current().trust.tags(self.folder, homes[0] if homes else None, self.id)

    # --- on the staff or not, and how it is run ------------------------------------------------

    @property
    def on_staff(self) -> bool:
        """Whether a staff file names it, read now. A caller that needs the staffer asks for it
        (`Staffer.find`); one that does not care leaves it a session."""
        return Context.current().trust.staff_file(self.id) is not None

    @property
    def launch(self) -> Launch:
        """How a runner starts it: by its title, in the folder it is filed under."""
        if self.folder is None:
            raise Refused(
                f"the folder {self.id} is filed under is not known, so claudestra cannot resume it there without forking it"
            )
        return Launch(self.id, self.name or self.id[:8], self.folder)


class Staffer(Session):
    """A session on the staff: one a staff file, staff.d/<session ID>.yaml, names, giving it a name, a
    folder on each machine and a job. Found with `Staffer.find` by a caller that needs one. Whether a session is on the staff can change at any time, so the staff file is read each time
    it is asked for, and refused once it is gone."""

    def __repr__(self) -> str:
        return f"Staffer({self.id!r})"

    @classmethod
    def find(cls, ref: str) -> Staffer:
        """A staffer, by its name, its session's full ID or an 8+ character prefix of it, or anything
        `Session.find` takes; refused if no staff file names it."""
        trust = Context.current().trust
        t = ref.strip()
        sf = trust.named(t) or next((f for f in trust.staff if len(t) >= 8 and f.session.startswith(t.lower())), None)
        if sf is None and (sf := trust.staff_file(Session.find(t).id)) is None:
            raise NoMatch(f"{ref!r} is not on the staff")
        return Staffer(sf.session)

    @property
    def staff_file(self) -> StaffFile:
        sf = Context.current().trust.staff_file(self.id)
        if sf is None:
            raise Refused(f"{self.id} is no longer on the staff")
        return sf

    @property
    def staff_name(self) -> str:
        """Its name on the staff, as its staff file gives it; its title is `name`."""
        return self.staff_file.name

    @property
    def scope(self) -> Scope | None:
        return Context.current().trust.scope(self.id)

    @property
    def autostart(self) -> bool:
        c = Context.current()
        return self.id in c.trust.autostart(c.machine.hostname)

    @property
    def resident(self) -> bool:
        """Whether it lives on this machine (`Trust.home`): its transcript is here, or, not yet filed, its staff
        file names this machine alone. A staffer with only a folder here lives elsewhere."""
        c = Context.current()
        return c.trust.resident(self.staff_file, c.model.sessions)

    @property
    def managers(self) -> list[Staffer]:
        """The folder-scope staffers on the machine it lives on whose folder there holds its own."""
        c = Context.current()
        return [Staffer(m.session) for m in c.trust.managers_over(self.staff_file, c.model.sessions)]

    @property
    def managed_by(self) -> str:
        """Who it answers to: its managers, or with none the device scope of the machine it lives on."""
        c = Context.current()
        return c.trust.managed_by(self.staff_file, c.model.sessions)

    @property
    def launch(self) -> Launch:
        """How a runner starts it: by its name on the staff, in the folder its staff file gives here."""
        sf = self.staff_file
        if sf.folder is None:
            raise Refused(f"{sf.file.name} gives no folder for {Context.current().machine.hostname}")
        return Launch(self.id, sf.name, sf.folder)
