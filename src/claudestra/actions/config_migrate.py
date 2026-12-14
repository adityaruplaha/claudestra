"""`claudestra config migrate`: write claudestra's config files in the layouts this claudestra writes
(docs/architecture.md §6.1, layouts.py).

An older file is read through its steps, but nothing in it changes until the user migrates it, at a terminal;
claudestra offers to on the first command there after an update. Whether a release still reads an old layout is the
user's call, made when the release drops it. A staff file claudestra did not write, one written by hand or by an
early claudestra, is rewritten in claudestra's layout from what it says, its comments dropped.

The config folder is shared with the other machines trust.yaml names, so a step is refused while another machine's
record says it cannot read the layout the step writes, or no record has arrived from it: the user updates claudestra
there first. Everything is migrated or nothing is, and the migration can be undone."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from .. import config
from ..config_file import ConfigFile, Read
from ..errors import Refused, Unchanged
from ..ops import migrate
from ..ops.common import Logged
from ..plan import Plan
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


@dataclass(frozen=True)
class Due:
    """A file `config migrate` writes afresh: one in an older layout, or one claudestra did not write."""

    kind: ConfigFile
    path: Path
    read: Read[BaseModel]

    @property
    def label(self) -> str:
        return self.kind.label(self.path)

    @property
    def outdated(self) -> bool:
        return self.kind.outdated(self.read)

    @property
    def foreign(self) -> bool:
        return self.kind.foreign(self.read)


def due(config_dir: Path) -> list[Due]:
    """The files of the config folder there is something to migrate in, of those that read."""
    found = [Due(kind, path, kind.read(path)) for kind, path in config.files(config_dir)]
    return [d for d in found if d.read.value is not None and (d.outdated or d.foreign)]


def needed(config_dir: Path) -> bool:
    """Whether there is anything to migrate: a file in an older layout, or a staff file claudestra did not write."""
    return bool(due(config_dir))


def commented(text: str) -> bool:
    """Whether a file holds comment lines of its own, which writing it afresh drops."""
    return any(line.lstrip().startswith("#") for line in text.splitlines())


class ConfigMigrate(Action):
    verb = "config migrate"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []
    reversible = True

    def __init__(self):
        super().__init__(None)
        self.due: list[Due] = []
        self.before: list[tuple[Due, str | None]] = []  # every file written, as it was, for an undo

    def check(self) -> None:
        c = self.context
        self.due = due(c.trust.config)
        if not self.due:
            raise Unchanged("every config file is in the layout this claudestra writes")
        here = c.machine.hostname.lower()
        others = [m.hostname for m in c.trust.machines.values() if m.hostname.lower() != here]
        layouts = {d.kind.layout.key: d.kind.layout for d in self.due if d.outdated}
        blocked = [
            f"{why} (it would be version {layout.version})"
            for layout in layouts.values()
            for why in migrate.unable(c.trust.config, others, layout, layout.version)
        ]
        if blocked:
            raise Refused(
                "another machine sharing the config could not read it once migrated: "
                + "; ".join(blocked)
                + ". Update claudestra there, run any claudestra command there so its record is written, let the "
                "config folder sync, then migrate"
            )

    def plan(self) -> Plan:
        """The facts are the files written afresh, each with the text it holds."""
        lines = []
        for d in self.due:
            if d.outdated:
                lines.append(f"{d.label}: version {d.read.version} becomes version {d.kind.layout.version}")
                lines += [f"  {line}" for line in d.read.changed]
            if d.foreign:
                name = self.context.name_of(d.path.stem)
                dropped = "; its comments go" if commented(d.read.text or "") else ""
                lines.append(f"{d.label}{f' ({name})' if name else ''}: rewritten in claudestra's layout{dropped}")
        return Plan.of(lines, tuple((d.path, d.read.text) for d in self.due))

    def apply(self, plan: Plan) -> None:
        c = self.context
        due = {d.path: d for d in self.due}
        try:
            for path, _ in plan.facts:
                d = due[path]
                before, _ = d.kind.migrate(d.path, c.name_of)
                self.before.append((d, before))
        except Exception:
            self.undo()
            raise

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged("", ", ".join(d.label for d in self.due))

    def undo(self) -> None:
        for d, before in self.before:
            d.kind.restore(d.path, before)
        self.before = []
        self.context.refresh()
