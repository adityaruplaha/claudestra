"""`claudestra autostart`: which of this machine's autostart staffers a call starts. The login unit runs it at login.

Running it at all is the user's and the login unit's, and a device scope's where the user allows it in trust.yaml's
`permissions`. Each staffer is then started as `session start (autostart)` allows, so a device scope starts only the
ones that rule lets it start, and is told of the rest. The session calling is left out: it is running already, and a
session never acts on itself.
"""

from __future__ import annotations

from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class Autostart(Action):
    """The autostart staffers on this machine, as trust.yaml lists them, but the session calling."""

    verb = "autostart"
    who = Kinds(frozenset({Kind.HUMAN, Kind.LOGIN}), frozenset({Kind.DEVICE}))
    changes = False

    def run(self) -> list[str]:
        c = self.context
        return [sid for sid in c.trust.autostart(c.machine.hostname) if sid != self.subject.session]
