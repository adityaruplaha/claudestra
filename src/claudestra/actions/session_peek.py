"""`claudestra session peek`: the screen of a session running in claudestra's tmux, without attaching, so a
manager can see a staffer held at a question or a permission prompt. Like `summary`, it is for those above the
session in the chain of command and its peers (docs/design.md §3)."""

from __future__ import annotations

from ..caller import Refused
from .base import ReadOnlyAction, tmux
from .permissions import require_may_read


class Peek(ReadOnlyAction):
    verb = "session peek"

    def __init__(self, session, lines: int = 40, socket: str | None = None):
        super().__init__(session)
        self.lines, self.socket = lines, socket

    def authorize(self) -> None:
        super().authorize()
        require_may_read("the screen", self, self.object)

    def run(self) -> list[str]:
        t = tmux(self.socket)
        w = t.window(self.object.id)
        if w is None:
            raise Refused(f"{self.object.id} is not running in claudestra's tmux, so there is no screen to show")
        return t.screen(w.id, self.lines)
