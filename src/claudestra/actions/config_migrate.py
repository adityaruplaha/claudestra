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

from pathlib import Path

from .. import layouts
from ..errors import Refused, Unchanged
from ..ops import migrate, trust_file
from ..ops import preferences as prefs
from ..ops import staff as staff_ops
from ..portable import atomic_write_text
from ..trust import STAFF
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


def older(trust) -> list[tuple[layouts.Layout, Path, int]]:
    """The files in an older layout than this claudestra writes: (their kind, the file, its version)."""
    out = []
    if trust.trust_file.is_file() and trust.version < layouts.TRUST.version:
        out.append((layouts.TRUST, trust.trust_file, trust.version))
    try:
        v = prefs.written_version(trust.config)
    except Refused:
        v = None
    if v is not None and v < layouts.PREFERENCES.version:
        out.append((layouts.PREFERENCES, prefs.path(trust.config), v))
    return out


def needed(trust) -> bool:
    """Whether there is anything to migrate: a file in an older layout, or a staff file claudestra did not write."""
    return bool(older(trust)) or bool(staff_ops.unwritten(trust.staff))


class ConfigMigrate(Action):
    verb = "config migrate"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []
    reversible = True

    def __init__(self):
        super().__init__(None)
        self.files: list[tuple[layouts.Layout, Path, int, list[str]]] = []  # kind, file, its version, what changes
        self.staff: dict[Path, tuple[str, str, str]] = {}  # file: (its name, its text, the text it becomes)
        self.before: dict[Path, str] = {}  # every file written, as it was, for an undo

    def check(self) -> None:
        c = self.context
        trust = c.trust
        if trust.trust_file.is_file() and trust.version > layouts.TRUST.version:
            raise Refused(f"trust.yaml is version {trust.version}, newer than this claudestra; update claudestra")
        self.files = []
        for layout, path, version in older(trust):
            raw = trust_file.read(path) if layout is layouts.TRUST else prefs.read_raw(path)
            self.files.append((layout, path, version, layout.upgrade(raw, path.name)[1]))
        self.staff = {
            sf.file: (sf.name, sf.file.read_text(), staff_ops.rewritten(sf)) for sf in staff_ops.unwritten(trust.staff)
        }
        if not self.files and not self.staff:
            raise Unchanged("every config file is in the layout this claudestra writes")
        here = c.machine.hostname.lower()
        others = [m.hostname for m in trust.machines.values() if m.hostname.lower() != here]
        blocked = [
            f"{why} (it would be version {layout.version})"
            for layout, _, _, _ in self.files
            for why in migrate.unable(trust.config, others, layout, layout.version)
        ]
        if blocked:
            raise Refused(
                "another machine sharing the config could not read it once migrated: "
                + "; ".join(blocked)
                + ". Update claudestra there, run any claudestra command there so its record is written, let the "
                "config folder sync, then migrate"
            )

    def describe(self) -> list[str]:
        plan = []
        for layout, path, version, changes in self.files:
            plan.append(f"{path.name}: version {version} becomes version {layout.version}")
            plan += [f"  {line}" for line in changes]
        for file, (name, text, _) in self.staff.items():
            dropped = "; its comments go" if staff_ops.hand_written(text) else ""
            plan.append(f"{STAFF}/{file.name} ({name}): rewritten in claudestra's layout{dropped}")
        return plan

    def run(self) -> None:
        c = self.context
        try:
            for layout, path, _, _ in self.files:
                self.before[path] = path.read_text()
                if layout is layouts.TRUST:
                    trust_file.migrated(path, c.name_of)
                else:
                    prefs.write(c.trust.config, {k: v for k, v in prefs.load(c.trust.config).items() if v is not None})
            for file, (_, text, new) in self.staff.items():
                self.before[file] = text
                atomic_write_text(file, new)
        except Exception:
            self.undo()
            raise

    def undo(self) -> None:
        for file, text in self.before.items():
            atomic_write_text(file, text)
        self.before = {}
        self.context.refresh()
