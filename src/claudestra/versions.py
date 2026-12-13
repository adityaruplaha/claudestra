"""Comparing versions, through `packaging.version` (PEP 440): claudestra's own releases, its plugin's, and Claude
Code's."""

from __future__ import annotations

from packaging.version import InvalidVersion, Version

# What text that is not a version reads as: PEP 440's lowest version, so it compares below every real one.
NO_VERSION = Version("0.dev0")


def version_key(text: str | None) -> Version:
    """`text` as a version to compare: a pre-release sorts below its release, and 2.1.100 after 2.1.99. Text that
    is not a version, or none at all, is `NO_VERSION`; this never raises."""
    try:
        return Version(text or "")
    except InvalidVersion:
        return NO_VERSION
