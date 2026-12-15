"""Claude Code's project folders, under ~/.claude/projects/, that hold nothing: as a move, a trash or a send leaves
one once it has taken a session's files away. Removing one is an rmdir, which refuses a folder that holds anything,
so nothing is deleted; making the folder again puts it back.
"""

from __future__ import annotations

from pathlib import Path

from ..claude_fs import ClaudeFS
from ..errors import Refused
from .common import guard


def empty(d: Path) -> bool:
    """Whether `d` is a folder, not a link to one, that holds nothing at all."""
    return d.is_dir() and not d.is_symlink() and not any(d.iterdir())


def remove_empty(fs: ClaudeFS, slug_name: str) -> None:
    d = fs.projects / slug_name
    guard(fs, d)
    try:
        d.rmdir()
    except OSError as e:
        raise Refused(f"{d} was not removed: {e.strerror}") from None


def make(fs: ClaudeFS, slug_name: str) -> None:
    """Make the folder again; one made meanwhile, as Claude Code makes it to file a session there, is left as it is."""
    (fs.projects / slug_name).mkdir(exist_ok=True)
