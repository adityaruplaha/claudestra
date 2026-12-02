"""`claudestra trust tag add|remove`: tags on a folder, which hold for every session under it, or on one session
(docs/design.md §5). The user's; adding them, on its own machine, a device scope's where the user allows it in
trust.yaml's `permissions`. Removing a tag is the user's alone."""

from __future__ import annotations

from pathlib import Path

from ..caller import Refused
from ..ops import trust_file
from ..trust import TAGS, tilde
from .base import Action
from .permissions import Kinds, on_this_machine, require_kind


class TrustTag(Action):
    """On a folder (a Path) or a session (its ID)."""

    verb = "trust tag"
    who = Kinds(frozenset({"human"}), frozenset({"device"}))
    needs: list[str] = []
    reversible = True

    def __init__(self, target: Path | str, add: bool, tags: list[str], host: str | None = None):
        super().__init__(target)
        self.add, self.tags, self.host = add, sorted(set(tags)), host
        self.before: str | None = None
        self.written = ""  # a folder as trust.yaml writes it
        self.now: frozenset[str] = frozenset()  # the tags it has before the change

    @property
    def is_folder(self) -> bool:
        return isinstance(self.object, Path)

    @property
    def where(self) -> str:
        host = self.host or self.context.machine.hostname
        return (
            f"{self.written} on {host}"
            if self.is_folder
            else f"{self.object} ({self.context.name_of(self.object) or '-'})"
        )

    def check(self) -> None:
        c = self.context
        if not self.tags or (unknown := [t for t in self.tags if t not in TAGS]):
            raise Refused(f"say which tags: {', '.join(TAGS)}" + (f"; not {', '.join(unknown)}" if self.tags else ""))
        if self.is_folder:
            host = self.host or c.machine.hostname
            mc = c.trust.machines.get(host.lower())
            if mc is None:
                raise Refused(f"{host} is not under machines in trust.yaml; add it with `claudestra trust machine add`")
            self.written = tilde(self.object, mc.home)  # written with ~ for that machine's home
            self.now = next(
                (t for f, t in c.trust.protected_raw.get(mc.hostname, []) if f == self.written), frozenset()
            )
        else:
            self.now = c.trust.session_tags.get(self.object, frozenset())
        if self.add and set(self.tags) <= self.now:
            raise Refused(f"{self.where} is already tagged {', '.join(self.tags)}")
        if not self.add and (missing := set(self.tags) - self.now):
            raise Refused(f"{self.where} is not tagged {', '.join(sorted(missing))}")

    def authorize(self) -> None:
        super().authorize()
        if not self.add:
            require_kind("removing a tag", self.subject, frozenset({"human"}))
        if self.is_folder:
            on_this_machine(self, host=self.host or self.context.machine.hostname)
        else:
            on_this_machine(self, self.object)

    @property
    def after(self) -> list[str]:
        return sorted(self.now | set(self.tags)) if self.add else sorted(self.now - set(self.tags))

    def describe(self) -> list[str]:
        change = "is tagged" if self.add else "is no longer tagged"
        left = f"; it keeps {', '.join(self.after)}" if not self.add and self.after else ""
        return [f"trust.yaml: {self.where} {change} {', '.join(self.tags)}{left}"]

    def run(self) -> None:
        c = self.context
        host = (self.host or c.machine.hostname).lower()

        def edit(raw: dict) -> None:
            if self.is_folder:
                mc = next(v for k, v in raw["machines"].items() if str(k).lower() == host)
                listed = mc.setdefault("protected", [])
                entry = next((e for e in listed if e["folder"] == self.written), None)
                if entry is None:
                    listed.append(entry := {"folder": self.written})
                entry["tags"] = self.after
                mc["protected"] = [e for e in listed if e["tags"]]
            else:
                raw["sessions"].setdefault(self.object, {})["tags"] = self.after

        self.before = trust_file.change(c.trust.trust_file, edit, c.name_of)

    def undo(self) -> None:
        trust_file.restore(self.context.trust.trust_file, self.before)
        self.context.refresh()
