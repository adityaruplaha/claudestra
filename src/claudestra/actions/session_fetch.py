"""`claudestra session fetch`: move a stopped session from another machine to this one (ops/transfer.py). The user's alone."""

from __future__ import annotations

import json
from pathlib import Path

from ..errors import Refused
from ..ops import preferences as prefs
from ..ops import transfer
from ..ops.common import Logged
from ..plan import Plan, note
from ..transport import Transport
from ..vocabulary import Kind, Scope
from .base import FS_CHECKS, Action
from .permissions import Kinds


class Fetch(Action):
    verb = "session fetch"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs = FS_CHECKS

    def __init__(
        self, session_id: str, host: str, src: str | None = None, dest: Path | None = None, copy_memory: bool = False
    ):
        super().__init__(session_id)
        self.host, self.src, self.dest, self.copy_memory = host, src, dest, copy_memory
        self.fetching: transfer.Fetching  # made by check()

    def transport(self) -> Transport:
        conf = self.context.trust.machines.get(self.host.lower())
        if conf is None:
            raise Refused(f"{self.host} is not under machines in trust.yaml")
        return self.context.transport(conf)

    def _device_scope(self) -> bool:
        return self.context.trust.scope(self.object) == Scope.DEVICE

    def check(self) -> None:
        if self._device_scope() and prefs.device_scopes_bound(self.context.trust.config):
            raise Refused(f"{self.object} is a device scope, bound to its own machine ({prefs.UNBIND})")
        c = self.context
        sf = c.trust.staff_file(self.object)
        self.fetching = transfer.plan_fetch(
            c.fs,
            c.machine.hostname,
            c.trust.machines,
            c.trust,
            self.object,
            self.transport(),
            self.src,
            self.dest,
            sf.folders if sf else {},
            self.copy_memory,
        )

    def plan(self) -> Plan:
        warn = (
            [note("warning: a device scope is moving to a machine it does not organise")]
            if self._device_scope()
            else []
        )
        return Plan.of([*warn, *self.fetching.plan.describe()], self.fetching)

    @property
    def about(self) -> str:
        return self.object

    def apply(self, plan: Plan) -> transfer.TransferPlan:
        c = self.context
        sf = c.trust.staff_file(self.object)
        return transfer.fetch(
            c.fs, c.machine.hostname, self.transport(), self.subject.describe(), plan.facts, sf.file if sf else None
        )

    def logged(self, plan: Plan, result: transfer.TransferPlan) -> Logged:
        return Logged(self.object, json.dumps(transfer.moved(result, self.context.machine.hostname).written()))
