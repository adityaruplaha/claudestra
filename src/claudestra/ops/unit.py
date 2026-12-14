"""`claudestra install login-unit`: the login unit (docs/architecture.md §7).

The unit records the exact paths of claudestra and claude found when it is installed, since the systemd
user manager's PATH need not hold either; when claude moves, the unit is reinstalled.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..errors import Refused
from ..portable import UNIT, atomic_write_text

PACKAGE = Path(__file__).resolve().parents[3]  # the checkout, for a claudestra run from one


def claudestra_command() -> list[str]:
    """How the unit runs claudestra: the installed `claudestra` if there is one, else through uv from the package."""
    exe = shutil.which("claudestra")
    # Not the package's own .venv, which uv rebuilds per machine; the `uv tool install` one, or uv.
    if exe and not Path(exe).resolve().is_relative_to(PACKAGE):
        return [exe]
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    return [uv, "run", "--quiet", "--project", str(PACKAGE), "claudestra"]


def claude_path() -> str:
    exe = shutil.which("claude")
    if not exe:
        raise Refused("claude is not on PATH, so the unit cannot record where it is")
    return str(Path(exe).absolute())


def unit_text(cmd: list[str], claude: str) -> str:
    return f"""# Written by `claudestra install login-unit` (docs/architecture.md §7). It records the exact paths of claudestra
# and claude found when it was installed, since this manager's PATH need not hold them. If claude
# moves, or the unit fails with "claude is not at …", reinstall the unit to record the new path.
[Unit]
Description=Start this machine's managing Claude Code sessions in claudestra's tmux session
Documentation=https://github.com/adityaruplaha/claudestra/blob/main/docs/architecture.md
After=graphical-session.target network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={shlex.join([*cmd, "autostart", "--claude", claude])}
KillMode=process

[Install]
WantedBy=graphical-session.target
"""


def expected() -> str:
    return unit_text(claudestra_command(), claude_path())


@dataclass(frozen=True)
class Install:
    """What installing the unit takes: its file written, where that is missing or differs, and the unit enabled,
    where it is not. A unit that is written, current and enabled takes nothing."""

    path: Path
    text: str
    write: bool
    enable: bool

    @property
    def needed(self) -> bool:
        return self.write or self.enable

    def describe(self) -> list[str]:
        if not self.needed:
            return ["already installed and current"]
        if not self.write:
            return [
                f"{self.path} is current, but the unit is not enabled",
                f"would run: systemctl --user enable {UNIT}",
            ]
        return [
            f"would write {self.path}:",
            *("    " + line for line in self.text.splitlines()),
            f"would run: systemctl --user daemon-reload; systemctl --user enable {UNIT}",
        ]


def enabled() -> bool:
    """Whether the user's systemd starts the unit at login."""
    return subprocess.run(["systemctl", "--user", "is-enabled", UNIT], capture_output=True, text=True).returncode == 0


def plan_install(path: Path) -> Install:
    text = expected()
    current = path.exists() and path.read_text() == text
    return Install(path, text, write=not current, enable=not (current and enabled()))


def install(plan: Install) -> list[str]:
    """Write the unit and enable it, as far as the plan says either is needed; what systemd answered."""
    if not plan.needed:
        return ["already installed and current"]
    steps = [["enable", UNIT]]
    if plan.write:
        plan.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(plan.path, plan.text)
        steps.insert(0, ["daemon-reload"])
    out = []
    for args in steps:
        r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
        out.append(f"systemctl --user {' '.join(args)}: " + ("ok" if r.returncode == 0 else r.stderr.strip()))
    out.append(f"it runs at the next login; `systemctl --user start {UNIT}` runs it now")
    return out


def plan_uninstall(path: Path) -> list[str]:
    """What removing the login unit at `path` would do; nothing where there is none."""
    return [f"would run: systemctl --user disable {UNIT}", f"would remove {path}"] if path.exists() else []


def uninstall(path: Path) -> list[str]:
    """Disable and remove the login unit at `path`; it stops nothing that is running."""
    if not path.exists():
        return []
    out = []
    r = subprocess.run(["systemctl", "--user", "disable", UNIT], capture_output=True, text=True)
    out.append(f"systemctl --user disable {UNIT}: " + ("ok" if r.returncode == 0 else r.stderr.strip()))
    path.unlink()
    out.append(f"removed {path}")
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    return out
