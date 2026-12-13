"""`claudestra preferences set`: set one of the user's preferences, the user's alone (docs/architecture.md §6.6)."""

from __future__ import annotations

from ..ops import preferences as prefs
from ..portable import atomic_write_text
from ..preferences import PREFERENCES
from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class SetPreference(Action):
    verb = "preferences set"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []
    reversible = True

    def __init__(self, key: str, value: str | int):
        super().__init__(key)
        self.value = value
        self.before: str | None = None

    def check(self) -> None:
        prefs.check(self.object, self.value)

    def describe(self) -> list[str]:
        meaning = PREFERENCES[self.object].means(self.value)
        return [f"{prefs.path(self.context.trust.config)}: {self.object} = {self.value} ({meaning})"]

    def run(self) -> None:
        p = prefs.path(self.context.trust.config)
        self.before = p.read_text() if p.is_file() else None
        prefs.save(self.context.trust.config, self.object, self.value)

    def undo(self) -> None:
        p = prefs.path(self.context.trust.config)
        if self.before is None:
            p.unlink()
        else:
            atomic_write_text(p, self.before)
