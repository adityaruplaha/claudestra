"""`claudestra config show`: trust.yaml as claudestra reads it, each session with its current name."""

from __future__ import annotations

from ..ops import trust_file
from .base import ReadOnlyAction
from .permissions import described


class ConfigShow(ReadOnlyAction):
    verb = "config show"

    def run(self) -> str:
        """The file as claudestra would write it, with names current."""
        return trust_file.shown(described)
