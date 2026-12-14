"""claudestra's lock: one for the machine, which every action that changes something holds while it reads the
disk again, checks itself against what it finds and writes (docs/architecture.md §5).

A second claudestra waits a short while for it, then is refused, naming who holds it where that is known. An
action that waits on another process (a session coming up, a staffer's records turn) lets the lock go for the
wait and takes it again after, so nothing else on the machine is held up by it.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path

from filelock import FileLock, Timeout

from .errors import Refused

LOCK_WAIT = 5.0  # seconds a claudestra waits for another to finish before it is refused


class Lock:
    """The lock file in claudestra's state folder, and beside it a note of who holds it, for the refusal."""

    def __init__(self, state: Path, wait: float = LOCK_WAIT):
        self.state, self.wait = state, wait
        self._file: FileLock | None = None
        self._holder: str | None = None  # what holds it in this process, while it is held

    @property
    def _note(self) -> Path:
        return self.state / "lock-holder"

    def _take(self, holder: str, wait: float) -> None:
        if self._file is None:
            self.state.mkdir(parents=True, exist_ok=True)
            self._file = FileLock(self.state / "lock")
        try:
            self._file.acquire(timeout=wait)
        except Timeout:
            who = ""
            with contextlib.suppress(OSError):
                who = self._note.read_text().strip()
            raise Refused(
                "another claudestra is changing something on this machine"
                + (f" ({who})" if who else "")
                + "; try again when it has finished"
            ) from None
        self._holder = holder
        self._note.write_text(f"{holder}, pid {os.getpid()}\n")

    def _drop(self) -> None:
        self._holder = None
        with contextlib.suppress(OSError):
            self._note.unlink()
        self._file.release()

    @contextlib.contextmanager
    def held(self, holder: str) -> Iterator[None]:
        """The lock, for the duration, in the name of `holder`: the action taken and who takes it. Refused where
        another claudestra still holds it after the wait."""
        self._take(holder, self.wait)
        try:
            yield
        finally:
            self._drop()

    @contextlib.contextmanager
    def released(self) -> Iterator[None]:
        """The lock let go for the duration, for a wait on another process, and taken again after, however long
        that takes, since the work in hand is to be finished. Nothing, where this process does not hold it."""
        holder = self._holder
        if holder is None:
            yield
            return
        self._drop()
        try:
            yield
        finally:
            self._take(holder, -1)
