"""`claudestra tags` with nothing to change: the folders and sessions trust.yaml tags (anyone)."""

from __future__ import annotations

from dataclasses import dataclass

from ..vocabulary import Tag, TagTarget
from .base import ReadOnlyAction


@dataclass(frozen=True)
class Tagged:
    """A folder or a session, as trust.yaml tags it: a folder with the machine it is on, a session with its name."""

    kind: TagTarget
    target: str  # the folder as trust.yaml writes it, or the session's ID
    beside: str  # the folder's machine, or the session's name
    tags: frozenset[Tag]


class TagsList(ReadOnlyAction):
    verb = "tags list"

    def run(self) -> list[Tagged]:
        c = self.context
        folders = [
            Tagged(TagTarget.FOLDER, f, h, tags) for h, entries in c.trust.protected_raw.items() for f, tags in entries
        ]
        sessions = [
            Tagged(TagTarget.SESSION, sid, c.name_of(sid) or "-", tags) for sid, tags in c.trust.session_tags.items()
        ]
        return folders + sessions
