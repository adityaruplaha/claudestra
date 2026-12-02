"""`claudestra config migrate`: write trust.yaml in the layout this claudestra writes (docs/architecture.md §6.1).

An older trust.yaml is read as it is, but nothing in it changes until the user migrates it, at a terminal;
claudestra offers to on the first command there after an update. Whether a release still reads an old layout
is the user's call, made when the release drops it."""

from __future__ import annotations

import copy

from ..caller import Refused
from ..ops import trust_file
from ..trust import VERSION
from .base import Action
from .permissions import Kinds


class ConfigMigrate(Action):
    verb = "config migrate"
    who = Kinds(frozenset({"human"}))
    needs: list[str] = []
    reversible = True

    def __init__(self):
        super().__init__(None)
        self.before: str | None = None
        self.from_version = 0
        self.changes_made: list[str] = []

    def check(self) -> None:
        path = self.context.trust.trust_file
        if not path.is_file():
            raise Refused("there is no trust.yaml to migrate")
        raw = trust_file.read(path)
        if raw["version"] == VERSION:
            raise Refused(f"trust.yaml is already version {VERSION}")
        if raw["version"] > VERSION:
            raise Refused(f"trust.yaml is version {raw['version']}, newer than this claudestra; update claudestra")
        self.from_version = raw["version"]
        self.changes_made = trust_file.migrate(copy.deepcopy(raw))

    def describe(self) -> list[str]:
        return [f"trust.yaml: version {self.from_version} becomes version {VERSION}"] + [
            f"  {line}" for line in self.changes_made
        ]

    def run(self) -> None:
        c = self.context
        self.before, _ = trust_file.migrated(c.trust.trust_file, c.name_of)

    def undo(self) -> None:
        trust_file.restore(self.context.trust.trust_file, self.before)
        self.context.refresh()
