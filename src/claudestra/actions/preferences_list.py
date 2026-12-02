"""`claudestra preferences list`: the user's preferences, read by anyone (docs/architecture.md §6.6)."""

from __future__ import annotations

from ..ops import preferences as prefs
from .base import ReadOnlyAction


class ShowPreferences(ReadOnlyAction):
    verb = "preferences list"

    def run(self) -> dict[str, str | int | None]:
        return prefs.load(self.context.trust.config)
