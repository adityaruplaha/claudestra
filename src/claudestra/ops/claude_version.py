"""Which Claude Code version a claude executable is, and whether a running session's is older.

A running session's version is in its pid file (`model.Run.version`); the version it would run once restarted is
that of the claude claudestra starts, asked once per process with `claude --version`.
"""

from __future__ import annotations

import functools
import re
import shutil
import subprocess

from ..versions import NO_VERSION, version_key

VERSION = re.compile(r"\d+(?:\.\d+)+")  # the version in what `claude --version` prints


@functools.cache
def of(exe: str) -> str | None:
    """The version `exe --version` reports, or None if it cannot be run or says none."""
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = VERSION.search(out)
    return m.group() if m else None


def current(exe: str | None = None) -> str | None:
    """The version of the claude claudestra would start: `exe`, or PATH's."""
    exe = exe or shutil.which("claude")
    return of(exe) if exe else None


def older(running: str | None, newest: str | None) -> bool:
    """Whether `running` is a version older than `newest`; never, where either is unknown."""
    a, b = version_key(running), version_key(newest)
    return NO_VERSION not in (a, b) and a < b


def outdated(runs, newest: str | None) -> bool:
    """Whether any of a session's runs is on a Claude Code older than `newest`."""
    return any(older(r.version, newest) for r in runs)
