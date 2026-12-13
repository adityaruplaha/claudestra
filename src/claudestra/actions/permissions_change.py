"""`claudestra permissions allow|deny|reset`: change who may do what, in trust.yaml's `permissions`
(docs/design.md §4). The section holds only what differs from the defaults the actions declare: allowing what a
default already allows, or denying what it never did, is refused, and undoing an override removes it. The
user's alone, and never itself changeable."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops import trust_file
from ..schema import Permission
from ..vocabulary import Kind, Relation
from .base import Action
from .permissions import Kinds, Relations, grantable_slugs, matrix

MODES = ("allow", "deny", "reset")
UNSET = Permission()  # an action whose rule trust.yaml leaves at its default


def default_slugs(rule) -> set[str]:
    if isinstance(rule, Relations):
        return {r.slug for r in rule.allowed if r.slug is not None}
    if isinstance(rule, Kinds):
        return {k.slug for k in rule.kinds}
    return set()


class ChangePermissions(Action):
    verb = "permissions"
    who = Kinds(frozenset({Kind.HUMAN}))
    needs: list[str] = []
    reversible = True

    def __init__(self, mode: str, key: str | None = None, who: str | None = None):
        super().__init__(key)
        self.mode, self.key, self.slug = mode, key, who
        self.before: str | None = None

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
            raise Refused(f"no action {self.key!r}; `claudestra permissions list` lists them")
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

    def describe(self) -> list[str]:
        if self.key is None:
            return ["trust.yaml: every permission back to its default"]
        if self.mode == "reset":
            what = f"{self.slug} on {self.key}" if self.slug else self.key
            return [f"trust.yaml: {what} back to the default"]
        entry = self.context.trust.permissions.get(self.key, UNSET)
        if self.slug in (entry.deny if self.mode == "allow" else entry.allow):
            return [f"trust.yaml: {self.key}: {self.slug} back to the default, which {self.mode}s it"]
        return [f"trust.yaml: {self.key}: {self.mode} {self.slug}, unlike the default"]

    def run(self) -> None:
        c, key, slug, mode = self.context, self.key, self.slug, self.mode

        def edit(raw: dict) -> None:
            perms = raw.setdefault("permissions", {}) or {}
            raw["permissions"] = perms
            if key is None:
                perms.clear()
                return
            entry = perms.setdefault(key, {})
            if mode == "reset":
                if slug is None:
                    perms.pop(key)
                else:
                    for k in ("allow", "deny"):
                        entry[k] = [x for x in entry.get(k, []) if x != slug]
                return
            opposite = "deny" if mode == "allow" else "allow"
            if slug in entry.get(opposite, []):
                entry[opposite] = [x for x in entry[opposite] if x != slug]
            else:
                entry.setdefault(mode, []).append(slug)

        self.before = trust_file.change(c.trust.trust_file, edit, c.name_of)

    def undo(self) -> None:
        trust_file.restore(self.context.trust.trust_file, self.before)
        self.context.refresh()
