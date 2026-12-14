"""`claudestra staff scope` with no scope given: the scope a staffer has (anyone)."""

from __future__ import annotations

from ..vocabulary import Scope
from .base import ReadOnlyAction


class ShowStaffScope(ReadOnlyAction):
    verb = "staff scope show"

    def __init__(self, session_id: str):
        super().__init__(session_id)

    def run(self) -> Scope | None:
        return self.context.trust.scopes.get(self.object)
