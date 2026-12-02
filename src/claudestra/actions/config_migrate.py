"""`claudestra config migrate`: write trust.yaml and the staff files in the layout this claudestra writes
(docs/architecture.md §6.1).

An older trust.yaml is read as it is, but nothing in it changes until the user migrates it, at a terminal;
claudestra offers to on the first command there after an update. Whether a release still reads an old layout
is the user's call, made when the release drops it. A staff file claudestra did not write, one written by hand
or by an early claudestra, is rewritten in claudestra's layout from what it says, its comments dropped."""

from __future__ import annotations

import copy
from pathlib import Path

from ..caller import Refused
from ..ops import staff as staff_ops
from ..ops import trust_file
from ..portable import atomic_write_text
from ..trust import STAFF, VERSION
from .base import Action
from .permissions import Kinds


def needed(trust) -> bool:
    """Whether there is anything to migrate: an older trust.yaml, or a staff file claudestra did not write."""
    return (trust.trust_file.is_file() and trust.version < VERSION) or bool(staff_ops.unwritten(trust.staff))


class ConfigMigrate(Action):
    verb = "config migrate"
    who = Kinds(frozenset({"human"}))
    needs: list[str] = []
    reversible = True

    def __init__(self):
        super().__init__(None)
        self.before: str | None = None
        self.from_version = VERSION
        self.changes_made: list[str] = []
        self.staff: dict[Path, tuple[str, str, str]] = {}  # file: (its name, its text, the text it becomes)
        self.staff_before: dict[Path, str] = {}

    def check(self) -> None:
        trust = self.context.trust
        path = trust.trust_file
        if path.is_file():
            raw = trust_file.read(path)
            if raw["version"] > VERSION:
                raise Refused(f"trust.yaml is version {raw['version']}, newer than this claudestra; update claudestra")
            self.from_version = raw["version"]
            self.changes_made = trust_file.migrate(copy.deepcopy(raw)) if raw["version"] < VERSION else []
        self.staff = {
            sf.file: (sf.name, sf.file.read_text(), staff_ops.rewritten(sf)) for sf in staff_ops.unwritten(trust.staff)
        }
        if self.from_version == VERSION and not self.staff:
            raise Refused(f"trust.yaml is version {VERSION} and claudestra wrote every staff file; nothing to migrate")

    def describe(self) -> list[str]:
        plan = []
        if self.from_version < VERSION:
            plan.append(f"trust.yaml: version {self.from_version} becomes version {VERSION}")
            plan += [f"  {line}" for line in self.changes_made]
        for file, (name, text, _) in self.staff.items():
            dropped = "; its comments go" if staff_ops.hand_written(text) else ""
            plan.append(f"{STAFF}/{file.name} ({name}): rewritten in claudestra's layout{dropped}")
        return plan

    def run(self) -> None:
        c = self.context
        if self.from_version < VERSION:
            self.before, _ = trust_file.migrated(c.trust.trust_file, c.name_of)
        for file, (_, text, new) in self.staff.items():
            self.staff_before[file] = text
            atomic_write_text(file, new)

    def undo(self) -> None:
        if self.before is not None:
            trust_file.restore(self.context.trust.trust_file, self.before)
        for file, text in self.staff_before.items():
            atomic_write_text(file, text)
        self.context.refresh()
