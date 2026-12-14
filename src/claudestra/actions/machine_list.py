"""`claudestra machine list`: the machines trust.yaml describes (anyone)."""

from __future__ import annotations

from ..trust import MachineConf
from .base import ReadOnlyAction


class MachineList(ReadOnlyAction):
    verb = "machine list"

    def run(self) -> list[MachineConf]:
        return list(self.context.trust.machines.values())
