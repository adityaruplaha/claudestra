"""`claudestra permissions list`: who may take each action, as the actions themselves declare it."""

from __future__ import annotations

from ..vocabulary import Relation
from .base import ReadOnlyAction
from .permissions import Rule, matrix


class Permissions(ReadOnlyAction):
    verb = "permissions list"

    def run(self) -> tuple[list[Relation], dict[str, Rule]]:
        """(the relations, in order; each verb's rule, permissions.Relations, Kinds or Anyone)."""
        return Relation.named(), matrix()
