"""`claudestra permissions list`: who may take each action, as the actions themselves declare it, with each case of a
command that has a rule of its own after the command."""

from __future__ import annotations

from ..vocabulary import Relation, RuleName
from .base import ReadOnlyAction
from .permissions import CaseRule, Rule, cases, matrix


class Permissions(ReadOnlyAction):
    verb = "permissions list"

    def run(self) -> tuple[list[Relation], dict[RuleName, Rule], dict[RuleName, CaseRule]]:
        """(the relations, in order; each rule by its name, permissions.Relations, Kinds or Anyone, a command's
        cases after it; the cases among them, by name)."""
        return Relation.named(), matrix(), cases()
