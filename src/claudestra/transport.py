"""The other machine, as `session send` and `session fetch` reach it (docs/architecture.md §8): a helper script
run there, and files copied to and from its ~/.claude. `Transport` is what the transfers are written against;
`SSHTransport` is how claudestra does it, over the user's own ssh."""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

from .errors import Refused
from .trust import MachineConf

PACKAGE_DIR = Path(__file__).resolve().parent


def helper_script() -> str:
    """portable.py's source, then remote_helper.py's: the far side runs the same shared code."""
    return (PACKAGE_DIR / "portable.py").read_text() + "\n\n" + (PACKAGE_DIR / "remote_helper.py").read_text()


def helper_reply(out: str, err: str, code: int) -> dict:
    """What the helper printed, or a refusal with what went wrong there."""
    try:
        data = json.loads(out.strip().splitlines()[-1]) if out.strip() else None
    except ValueError:
        data = None
    if code != 0 or not isinstance(data, dict) or "error" in data:
        why = data.get("error") if isinstance(data, dict) else (err.strip() or out.strip())[:300]
        raise Refused(f"on the other machine: {why}")
    return data


class Transport:
    """The other machine: run the helper there, and copy files under its ~/.claude."""

    hostname: str
    home: Path

    def helper(self, req: dict) -> dict:
        raise NotImplementedError

    def push(self, staging: Path, rels: list[str]) -> None:
        raise NotImplementedError

    def pull(self, rels: list[str], staging: Path) -> None:
        raise NotImplementedError


class SSHTransport(Transport):
    def __init__(self, conf: MachineConf):
        if not conf.ssh:
            raise Refused(
                f"trust.yaml gives {conf.hostname} no ssh address, so it accepts no connections (docs/architecture.md §8)"
            )
        self.hostname, self.home, self.target = conf.hostname, conf.home, conf.ssh

    def helper(self, req: dict) -> dict:
        r = subprocess.run(
            ["ssh", self.target, "python3 - " + shlex.quote(json.dumps(req))],
            input=helper_script(),
            capture_output=True,
            text=True,
            timeout=300,
        )
        return helper_reply(r.stdout, r.stderr, r.returncode)

    def _rsync(self, src: str, dst: str, rels: list[str]) -> None:
        r = subprocess.run(
            ["rsync", "-a", "--checksum", "--files-from=-", src, dst],
            input="\n".join(rels) + "\n",
            capture_output=True,
            text=True,
            timeout=3600,
        )
        if r.returncode != 0:
            raise Refused(f"rsync failed ({r.returncode}): {r.stderr.strip()[:300]}")

    def push(self, staging: Path, rels: list[str]) -> None:
        self._rsync(f"{staging}/", f"{self.target}:.claude/", rels)

    def pull(self, rels: list[str], staging: Path) -> None:
        staging.mkdir(parents=True, exist_ok=True)  # rsync makes the last folder of its destination, and no more
        self._rsync(f"{self.target}:.claude/", f"{staging}/", rels)
