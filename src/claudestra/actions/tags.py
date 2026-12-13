"""`claudestra tags`: the tags on a folder, which hold for every session under it, or on one session (docs/design.md
§5). One change adds some and removes others, all or nothing. The user's; adding, on its own machine, a device
scope's where the user allows it in trust.yaml's `permissions`. Removing a tag is the user's alone."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused, Unchanged
from ..ops import trust_file
from ..trust import tilde
from ..vocabulary import Kind, Tag
from .base import Action
from .permissions import Kinds, on_this_machine, require_kind


class Tags(Action):
    """On a folder (a Path) or a session (its ID)."""

    verb = "tags"
    who = Kinds(frozenset({Kind.HUMAN}), frozenset({Kind.DEVICE}))
    needs: list[str] = []
    reversible = True

    def __init__(self, target: Path | str, add=(), remove=(), host: str | None = None):
        super().__init__(target)
        self.add, self.remove, self.host = frozenset(add), frozenset(remove), host  # tags, as they were given
        self.before: str | None = None
        self.written = ""  # a folder as trust.yaml writes it
        self.now: frozenset[Tag] = frozenset()  # the tags it has before the change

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
        given = self.add | self.remove
        if not given or (unknown := sorted(t for t in given if t not in Tag)):
            raise Refused(f"say which tags: {', '.join(Tag)}" + (f"; not {', '.join(unknown)}" if given else ""))
        if both := self.add & self.remove:
            raise Refused(f"{', '.join(sorted(both))} is both added and removed")
        if self.is_folder:
            host = self.host or c.machine.hostname
            mc = c.trust.machines.get(host.lower())
            if mc is None:
                raise Refused(f"{host} is not under machines in trust.yaml; add it with `claudestra machine add`")
            self.written = tilde(self.object, mc.home)  # written with ~ for that machine's home
            self.now = next(
                (t for f, t in c.trust.protected_raw.get(mc.hostname, []) if f == self.written), frozenset()
            )
        else:
            self.now = c.trust.session_tags.get(self.object, frozenset())
        if self.add <= self.now and not self.remove & self.now:  # what was asked for holds already
            held = [f"tagged {', '.join(sorted(self.add))}"] if self.add else []
            held += [f"not tagged {', '.join(sorted(self.remove))}"] if self.remove else []
            raise Unchanged(f"{self.where} is {' and '.join(held)} already")

    def authorize(self) -> None:
        super().authorize()
        if self.remove:
            require_kind("removing a tag", self.subject, frozenset({Kind.HUMAN}))
        if self.is_folder:
            on_this_machine(self, host=self.host or self.context.machine.hostname)
        else:
            on_this_machine(self, self.object)

    @property
    def after(self) -> list[Tag]:
        return sorted(Tag(t) for t in (self.now | self.add) - self.remove)

    def describe(self) -> list[str]:
        was = ", ".join(sorted(self.now)) or "none"
        return [f"trust.yaml: {self.where}: tags {was} become {', '.join(self.after) or 'none'}"]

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
