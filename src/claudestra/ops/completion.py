"""Shell completion for `claudestra` and `clost`, installed into the user's own shell (docs/architecture.md §10).

The script comes from typer, made to cover `clost` too, since click looks for a variable named after the
command (`_CLOST_COMPLETE`) and the script sets only claudestra's. zsh and bash source it from their startup
file, by one marked line that does nothing where completion is not loaded; fish loads it from its
completions folder. Installing only adds completion, so anyone may do it, and claudestra's plugin does
when a session starts.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ..portable import atomic_write_text, xdg
from ..typer_internals import completion_script
from .common import without_ours

SHELLS = ("zsh", "bash", "fish")
MARK = "# claudestra: shell completion"


def user_shell() -> str | None:
    name = os.path.basename(os.environ.get("SHELL", ""))
    return name if name in SHELLS else None


def script(shell: str) -> str:
    s = completion_script("claudestra", "_CLAUDESTRA_COMPLETE", shell)
    if shell == "zsh":
        return s.rstrip() + "\ncompdef _claudestra_completion clost\n"
    if shell == "bash":
        s = s.replace("_CLAUDESTRA_COMPLETE=complete_bash $1", "_CLAUDESTRA_COMPLETE=complete_bash claudestra")
        return s.rstrip() + "\ncomplete -o default -F _claudestra_completion clost\n"
    return s.rstrip() + "\n" + s.strip().replace("--command claudestra", "--command clost", 1) + "\n"


def _data(home: Path) -> Path:
    return xdg("XDG_DATA_HOME", home, ".local/share")


def files(shell: str, home: Path) -> tuple[Path, Path | None]:
    """Where the script goes, and the startup file that sources it (none for fish)."""
    if shell == "fish":
        conf = xdg("XDG_CONFIG_HOME", home, ".config")
        return conf / "fish" / "completions" / "claudestra.fish", None
    rc = Path(os.environ.get("ZDOTDIR") or home) / ".zshrc" if shell == "zsh" else home / ".bashrc"
    return _data(home) / "claudestra" / f"completion.{shell}", rc


def line(shell: str, target: Path) -> str:
    loaded = "(( $+functions[compdef] ))" if shell == "zsh" else "type complete >/dev/null 2>&1"
    return f'{loaded} && [ -r "{target}" ] && source "{target}"  {MARK}'


def ours(line: str) -> bool:
    """Whether a line of a startup file is the one claudestra added."""
    return line.endswith(MARK)


def installed(shell: str | None, home: Path) -> str | None:
    """Where it is installed and current, or None if it is not."""
    if shell is None:
        return None
    target, rc = files(shell, home)
    if not target.is_file() or target.read_text() != script(shell):
        return None
    if rc is not None and line(shell, target) not in (rc.read_text() if rc.is_file() else ""):
        return None
    return f"in {target}" + (f", sourced by {rc}" if rc else "")


@dataclass(frozen=True)
class FileChange:
    """One thing an install or an uninstall does to a file: the file, the text it is left holding (None: it is
    removed), and what that is called, as an order: "write …", "remove …"."""

    file: Path
    text: str | None
    order: str


def plan_install(shell: str, home: Path) -> list[FileChange]:
    """What installing completion for `shell` takes: its script written, and the line that loads it added to the
    shell's startup file; nothing where both are in place."""
    target, rc = files(shell, home)
    changes = []
    if not target.is_file() or target.read_text() != script(shell):
        changes.append(FileChange(target, script(shell), f"write {target}"))
    if rc is not None:
        text = rc.read_text() if rc.is_file() else ""
        want = line(shell, target)
        if want not in text:
            lines = without_ours(text.splitlines(), ours, [want])  # an older line of ours goes
            changes.append(FileChange(rc, "\n".join(lines) + "\n", f"add to {rc}: {want}"))
    return changes


def plan_uninstall(home: Path) -> list[FileChange]:
    """What removing completion from every shell it was installed in takes: the script, and the marked startup
    line."""
    changes = []
    for shell in SHELLS:
        target, rc = files(shell, home)
        if target.exists():
            changes.append(FileChange(target, None, f"remove {target}"))
        if rc is not None and rc.is_file() and MARK in (text := rc.read_text()):
            lines = without_ours(text.splitlines(), ours)
            changes.append(FileChange(rc, "\n".join(lines) + "\n", f"take claudestra's line out of {rc}"))
    return changes


def carry_out(changes: list[FileChange]) -> None:
    for change in changes:
        if change.text is None:
            change.file.unlink()
        else:
            change.file.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(change.file, change.text)
