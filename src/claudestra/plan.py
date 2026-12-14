"""What an action would do, as data (docs/architecture.md §5): a plan is made, shown, made again inside the lock,
and the one made there is what runs, only if it is the one that was shown.

A plan holds the lines a person reads, each marked for what it says, and the facts the action runs on. Two plans
are the same plan when both are equal, so the facts are values: paths, names, records as they were read.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .vocabulary import Mark


@dataclass(frozen=True)
class Item:
    """One line of a plan."""

    text: str
    mark: Mark = Mark.CHANGE


def note(text: str) -> Item:
    return Item(text, Mark.NOTE)


def same(text: str) -> Item:
    return Item(text, Mark.SAME)


@dataclass(frozen=True)
class Plan:
    items: tuple[Item, ...] = ()
    facts: Any = None  # what the action runs on, in whatever type it keeps them

    @classmethod
    def of(cls, lines: Iterable[str | Item], facts: Any = None) -> Plan:
        """A plan of these lines, each a change unless it is marked otherwise."""
        return cls(tuple(x if isinstance(x, Item) else Item(x) for x in lines), facts)

    @property
    def lines(self) -> list[str]:
        return [item.text for item in self.items]

    @property
    def changes(self) -> bool:
        """Whether it does anything: a plan of what holds already, and of notes, changes nothing."""
        return any(item.mark is Mark.CHANGE for item in self.items)


@dataclass(frozen=True)
class Did:
    """What an action reports having done, step by step, where its steps are the work's own account of itself."""

    lines: tuple[str, ...] = ()

    @classmethod
    def of(cls, lines: Iterable[str]) -> Did:
        return cls(tuple(lines))
