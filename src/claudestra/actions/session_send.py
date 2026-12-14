"""`claudestra session send`: move a stopped session from this machine to another (ops/transfer.py). The user's alone,
and the user confirms by typing the session's full ID, since what a transcript read is not visible from its
folder (docs/architecture.md §6.3)."""

from __future__ import annotations

import json
from pathlib import Path

from ..errors import Refused
from ..ops import preferences as prefs
from ..ops import transfer
from ..ops.common import Logged
from ..plan import Plan, note
from ..transport import Transport
from ..vocabulary import Relation, Scope
from .base import FS_CHECKS, SessionAction
from .permissions import Relations


class Send(SessionAction):
    verb = "session send"
    who = Relations(frozenset({Relation.USER}), frozenset())  # moving between machines is the user's alone
    needs = FS_CHECKS

    def __init__(self, session, host: str, dest: str | None = None, src: Path | None = None, copy_memory: bool = False):
        super().__init__(session)
        self.host, self.dest, self.src, self.copy_memory = host, dest, src, copy_memory
        self.sending: transfer.Sending  # made by check()

    def transport(self) -> Transport:
        conf = self.context.trust.machines.get(self.host.lower())
        if conf is None:
            raise Refused(f"{self.host} is not under machines in trust.yaml")
        return self.context.transport(conf)

    def _device_scope(self) -> bool:
        return self.context.trust.scope(self.session.id) == Scope.DEVICE

    def check(self) -> None:
        if self._device_scope() and prefs.device_scopes_bound(self.context.trust.config):
            raise Refused(f"{self.session.id} is a device scope, bound to its own machine ({prefs.UNBIND})")
        c, r = self.context, self.session.record
        if r is None:
            raise Refused(f"{self.session.id} has no transcript on this machine")
        self.sending = transfer.plan_send(
            c.fs,
            c.machine.hostname,
            c.trust.machines,
            c.trust,
            r,
            self.transport(),
            self.dest,
            self.src,
            self.copy_memory,
        )

    def plan(self) -> Plan:
        warn = (
            [note("warning: a device scope is moving to a machine it does not organise")]
            if self._device_scope()
            else []
        )
        return Plan.of([*warn, *self.sending.plan.describe()], self.sending)

    def apply(self, plan: Plan) -> transfer.TransferPlan:
        c = self.context
        return transfer.send(c.fs, c.machine.hostname, self.transport(), self.subject.describe(), plan.facts)

    def logged(self, plan: Plan, result: transfer.TransferPlan) -> Logged:
        return Logged(self.session.id, json.dumps(transfer.moved(result, self.context.machine.hostname).written()))
