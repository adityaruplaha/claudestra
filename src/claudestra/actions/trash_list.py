"""`claudestra trash list`: the trash, each entry with its manifest where it has one (anyone)."""

from __future__ import annotations

from pathlib import Path

from ..ops import trash as trash_ops
from ..schema import Manifest
from .base import ReadOnlyAction


class TrashList(ReadOnlyAction):
    verb = "trash list"

    def run(self) -> list[tuple[Path, Manifest | None]]:
        return trash_ops.entries(self.context.fs)
