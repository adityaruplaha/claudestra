"""The folders claudestra keeps its own files in, worked out once, when the context is made."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .portable import STATE, UNIT, state_dir, xdg

CONFIG_ENV = "CLAUDESTRA_CONFIG"  # overrides where the config is; honoured for the user only, as --config is


@dataclass(frozen=True)
class Paths:
    config: Path  # trust.yaml, staff.d/ and what else the machines share
    state: Path  # the log, the lock, backups, and the files claudestra and its plugin exchange
    staging: Path  # where a session's files wait on their way to or from another machine
    cache: Path  # what can be fetched again: the latest release seen
    unit: Path  # the login unit's file

    @classmethod
    def of(cls, home: Path, config: Path | None = None) -> Paths:
        """The folders under `home`, as the XDG variables place them; the config folder is `config` if given,
        or $CLAUDESTRA_CONFIG's."""
        cache = xdg("XDG_CACHE_HOME", home, ".cache") / STATE
        return cls(
            config=config or Path(os.environ.get(CONFIG_ENV) or xdg("XDG_CONFIG_HOME", home, ".config") / STATE),
            state=state_dir(home),
            staging=cache / "staging",
            cache=cache,
            unit=xdg("XDG_CONFIG_HOME", home, ".config") / "systemd" / "user" / UNIT,
        )
