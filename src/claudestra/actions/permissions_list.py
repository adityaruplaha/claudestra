"""`claudestra permissions list`: who may take each action, as the actions themselves declare it, with each
sub-rule after the command it is a case of."""

from __future__ import annotations

from ..vocabulary import Relation
from .base import ReadOnlyAction
from .permissions import Rule, SubRule, matrix, sub_rules


class Permissions(ReadOnlyAction):
    verb = "permissions list"

    def run(self) -> tuple[list[Relation], dict[str, Rule], dict[str, SubRule]]:
        """(the relations, in order; each rule by its name, permissions.Relations, Kinds or Anyone, a command's
        sub-rules after it; the sub-rules among them, by name)."""
        return Relation.named(), matrix(), sub_rules()
