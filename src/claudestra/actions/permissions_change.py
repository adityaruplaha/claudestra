"""`claudestra permissions allow|deny|reset`: change who may do what, in trust.yaml's `permissions`
(docs/design.md §4). The section holds only what differs from the defaults the actions declare: allowing what a
default already allows, or denying what it never did, is refused, and undoing an override removes it. The
user's alone, and never itself changeable."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops import trust_file
from ..plan import Plan
from ..schema import CASE, Permission
from ..vocabulary import Kind, Relation
from .base import Action
from .permissions import Kinds, default_slugs, described, grantable_slugs, matrix

MODES = ("allow", "deny", "reset")
UNSET = Permission()  # an action whose rule trust.yaml leaves at its default


class ChangePermissions(Action):
    verb = "permissions"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []

    def __init__(self, mode: str, key: str | None = None, who: str | None = None):
        super().__init__(key)
        self.mode, self.key, self.slug = mode, key, who

    def check(self) -> None:
        if self.mode not in MODES:
            raise Refused(f"{self.mode!r} is not one of {', '.join(MODES)}")
        current = self.context.trust.permissions
        if self.key is None:
            if self.mode != "reset":
                raise Refused(f"{self.mode} needs an action and who")
            if not current:
                raise Unchanged("trust.yaml holds no permissions that differ from the defaults")
            return
        rule = matrix().get(self.key)
        if rule is None:
            raise Refused(
                f"no rule {self.key!r}; `claudestra permissions list` lists them, a command by its words and a case "
                f"of it with a rule of its own as the command, `{CASE}` and the case"
            )
        if self.key == self.verb:
            raise Refused("who may change the permissions is fixed: the user")
        entry = current.get(self.key, UNSET)
        if self.mode == "reset":
            if entry == UNSET:
                raise Unchanged(f"{self.key} has its default rule already")
            if self.slug is not None and self.slug not in entry.allow + entry.deny:
                raise Unchanged(f"{self.key}: nothing about {self.slug} differs from the default")
            return
        if self.slug is None:
            raise Refused(f"{self.mode} needs who: a relation or kind, as `claudestra permissions list` names them")
        may_add, may_take = grantable_slugs(rule)
        default = default_slugs(rule)
        if self.mode == "allow":
            if self.slug in entry.deny:
                return  # undoing a deny
            if self.slug in default or self.slug in entry.allow:
                raise Unchanged(f"{self.key}: {self.slug} is allowed it already")
            if self.slug not in may_add:
                raise Refused(
                    f"{self.key} cannot be allowed to {self.slug}; it can be given {', '.join(sorted(may_add)) or 'nothing'}"
                )
        else:
            if self.slug in entry.allow:
                return  # undoing an allow
            if self.slug not in default or self.slug in entry.deny:
                raise Unchanged(f"{self.key}: {self.slug} is not allowed it")
            if self.slug not in may_take:
                raise Refused(
                    f"{self.key} cannot be denied to {self.slug}"
                    + ("; the user is never denied anything" if self.slug == Relation.USER.slug else "")
                )

    def plan(self) -> Plan:
        """What changes for the one relation or kind named, or for all of them. What the rule holds about any
        other is not part of the plan, so several changes to one rule are planned together and made in turn."""
        if self.key is None:
            return Plan.of(["trust.yaml: every permission back to its default"])
        entry = self.context.trust.permissions.get(self.key, UNSET)
        if self.mode == "reset":
            what = f"{self.slug} on {self.key}" if self.slug else self.key
            return Plan.of([f"trust.yaml: {what} back to the default"])
        if self.slug in (entry.deny if self.mode == "allow" else entry.allow):
            return Plan.of([f"trust.yaml: {self.key}: {self.slug} back to the default, which {self.mode}s it"])
        return Plan.of([f"trust.yaml: {self.key}: {self.mode} {self.slug}, unlike the default"])

    def after(self, entry: Permission) -> Permission:
        """The action's departures from its default once this change is made to `entry`, the ones it has now:
        all gone, the one about `slug` gone, or `slug` allowed or denied, which takes back the opposite where that
        is what differs."""
        slug, mode = self.slug, self.mode
        if slug is None:
            return UNSET
        others = {"allow": [x for x in entry.allow if x != slug], "deny": [x for x in entry.deny if x != slug]}
        if mode == "reset" or slug in (entry.deny if mode == "allow" else entry.allow):
            return Permission(**others)
        return Permission(**others | {mode: [*getattr(entry, mode), slug]})

    def apply(self, plan: Plan) -> None:
        if self.key is None:
            edit = trust_file.reset_permissions()
        else:
            entry = self.context.trust.permissions.get(self.key, UNSET)
            edit = trust_file.set_permissions({self.key: self.after(entry)})
        trust_file.change(edit, described)
