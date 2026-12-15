"""The transport over SSH, with a stand-in for rsync on the PATH: what it needs in place before rsync runs."""

from pathlib import Path

import pytest

from claudestra import transport
from claudestra.trust import MachineConf

# Succeeds only where the destination, its last argument, is a folder already there.
RSYNC = '#!/bin/sh\nfor last; do :; done\n[ -d "$last" ] || { echo "no $last" >&2; exit 11; }\n'


def test_a_pull_makes_the_folder_it_copies_into(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """rsync makes only the last folder of its destination, so a staging folder several levels under a cache
    that does not exist yet is made before it runs."""
    (bin_ := tmp_path / "bin").mkdir()
    (bin_ / "rsync").write_text(RSYNC)
    (bin_ / "rsync").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_), prepend=":")
    other = MachineConf(hostname="other", home=Path("/home/other"), ssh="other@host", machine_id=None, autostart=[])
    transport.SSHTransport(other).pull(["projects/x/a.jsonl"], tmp_path / "cache" / "staging" / "one" / "in")
