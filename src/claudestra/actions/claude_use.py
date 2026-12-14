"""`--claude`: the claude that the sessions this call starts are run with, in place of PATH's.

Which program runs a session is who that session is, so only the user and the login unit may name one; the config
cannot grant it to anyone else.
"""

from __future__ import annotations

from ..vocabulary import Kind
from .base import Action
from .permissions import Kinds


class UseClaude(Action):
    """Have the context start sessions with this claude from now on."""

    verb = "--claude"
    who = Kinds(frozenset({Kind.HUMAN, Kind.LOGIN}))
    changes = False

    def __init__(self, path: str):
        super().__init__(path)
        self.path = path

    def run(self) -> str:
        self.context.claude = self.path
        return self.path
