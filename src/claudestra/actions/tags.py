"""`claudestra tags`: the tags on a folder, which hold for every session under it, or on one session (docs/design.md
§5). One change adds some and removes others, all or nothing. The user's; adding, on its own machine, a device
scope's where the user allows it in trust.yaml's `permissions`. Removing a tag is the user's alone."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from ..errors import Refused, Unchanged
from ..ops import trust_file
from ..plan import Plan
from ..trust import tilde
from ..vocabulary import Kind, Tag
from .base import Action
from .permissions import Kinds, on_this_machine, require_kind


@dataclass(frozen=True)
class Changed:
    """A change of tags given as those added and those removed."""

    add: Iterable[str] = ()
    remove: Iterable[str] = ()

    def of(self, now: frozenset[Tag]) -> tuple[frozenset[str], frozenset[str]]:
        return frozenset(self.add), frozenset(self.remove)


@dataclass(frozen=True)
class Exactly:
    """A change of tags given as the set to be left with, whatever the target has when the change is made."""

    tags: frozenset[str]

    def of(self, now: frozenset[Tag]) -> tuple[frozenset[str], frozenset[str]]:
        return self.tags - now, now - self.tags


class Tags(Action):
    """On a folder (a Path) or a session (its ID)."""

    verb = "tags"
    who = Kinds(frozenset({Kind.HUMAN}), frozenset({Kind.DEVICE}))
    needs: list[str] = []

    def __init__(self, target: Path | str, change: Changed | Exactly, host: str | None = None):
        super().__init__(target)
        self.change, self.host = change, host
        # The tags added and removed, as they were given, worked out from the tags it has each time it is checked
        self.add: frozenset[str] = frozenset()
        self.remove: frozenset[str] = frozenset()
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
        mc = c.trust.machines.get((self.host or c.machine.hostname).lower()) if self.is_folder else None
        if mc is not None:
            self.written = tilde(self.object, mc.home)  # written with ~ for that machine's home
            self.now = next(
                (t for f, t in c.trust.protected_raw.get(mc.hostname, []) if f == self.written), frozenset()
            )
        else:
            self.now = c.trust.session_tags.get(self.object, frozenset()) if not self.is_folder else frozenset()
        self.add, self.remove = self.change.of(self.now)
        given = self.add | self.remove
        if not given or (unknown := sorted(t for t in given if t not in Tag)):
            raise Refused(f"say which tags: {', '.join(Tag)}" + (f"; not {', '.join(unknown)}" if given else ""))
        if both := self.add & self.remove:
            raise Refused(f"{', '.join(sorted(both))} is both added and removed")
        if self.is_folder and mc is None:
            host = self.host or c.machine.hostname
            raise Refused(f"{host} is not under machines in trust.yaml; add it with `claudestra machine add`")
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

    def plan(self) -> Plan:
        """The facts are the folder as trust.yaml writes it, for a folder, and the tags it or the session is left
        with."""
        was = ", ".join(sorted(self.now)) or "none"
        return Plan.of(
            [f"trust.yaml: {self.where}: tags {was} become {', '.join(self.after) or 'none'}"],
            (self.written, tuple(self.after)),
        )

    @property
    def about(self) -> str:
        return "" if self.is_folder else self.object

    def apply(self, plan: Plan) -> None:
        written, after = plan.facts
        if self.is_folder:
            host = self.host or self.context.machine.hostname
            edit = trust_file.set_folder_tags(host, written, list(after))
        else:
            edit = trust_file.set_session_tags(self.object, list(after))
        trust_file.change(edit)
