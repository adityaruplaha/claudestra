"""`claudestra install guard`: what keeps sessions out of claudestra's config (docs/architecture.md §6.5).

Two layers, both in the user's own Claude Code settings. **Deny rules** for the Read and Edit tools and the
shell's common file commands; a rule does not expand variables, so a config folder away from
`~/.config/claudestra` is written as its resolved path as well. And a **`PreToolUse` hook**, `guard.py` in
the config folder, which refuses a tool call that names the folder, catching an interpreter that opens a
file there, which the rules miss, and refuses an edit of the settings that would take the hook out. The
hook holds in every permission mode, bypass included. Where the user has turned the sandbox on, the folder
is hidden from it too, and claudestra itself is run outside it so that it can still read its config.

Installing only adds protection, so anyone may run it, the plugin's `SessionStart` hook included; nothing
in claudestra takes it away. `--managed` prints the same for managed settings, which no session can
change, but which need root to install.
"""

from __future__ import annotations

import copy
import json
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

from ..claude_fs import ClaudeFS
from ..errors import Refused
from ..portable import atomic_write_text
from .common import without_ours

DEFAULT = "/home/*/.config/claudestra"  # every user's default config folder; `*` does not cross a /
TOOLS = ("Read", "Edit")  # a Read deny also blocks writes; Edit covers every editing tool
COMMANDS = ("claudestra *", "clost *")  # run outside the sandbox; a bare name matches no command with arguments
MATCHER = "Bash|Read|Edit|MultiEdit|Write|NotebookEdit|Grep|Glob"
GUARD = "guard.py"
MANAGED = Path("/etc/claude-code")
DROP_IN = MANAGED / "managed-settings.d" / "claudestra.json"

# The same on every machine, so a config folder kept in step between machines carries it unchanged: it
# finds the config folder from where it lies, and the home folder and Claude Code's settings as it runs.
# A shell command is refused for a path-like word that resolves into the folder, not for any mention of
# its name, so a command that only mentions it (grepping docs for it, say) runs.
GUARD_SOURCE = r'''"""Written by `claudestra install guard`, which rewrites it: a Claude Code PreToolUse hook that refuses a
session's tool call touching claudestra's config folder, the one this file lies in, or an edit of the
settings that would remove this hook (claudestra's docs/architecture.md §6.5). It fails open on input it cannot
read, rather than block every call."""

import json
import os
import re
import sys

HOOK = os.path.abspath(__file__)  # as the settings name it, which an edit of them must keep
CONFIG = os.path.realpath(os.path.dirname(HOOK))
CLAUDE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
SETTINGS = os.path.realpath(os.path.join(CLAUDE, "settings.json"))
# The words of a shell command: what lies between spaces, quotes and shell operators; and the path-like
# runs inside a word, from the root, the home folder or a variable (`x>$HOME/...`, `--to=/...`). Each is
# resolved, a relative one against the session's folder; a word that only mentions the folder's name
# resolves elsewhere and passes.
WORD = re.compile(r"""[^\s'"`;|&<>()]+""")
PATH = re.compile(r"""(?:~|\$\{?[A-Za-z_]\w*\}?|/)[^\s'"`;|&<>()=]*""")


def inside(p, cwd=None):
    p = os.path.expanduser(os.path.expandvars(p))
    p = os.path.realpath(os.path.join(cwd, p) if cwd else p)
    return p == CONFIG or p.startswith(CONFIG + os.sep)


def refuse(tool, i, cwd):
    if cwd and inside(cwd):
        return True
    if tool == "Bash":
        command = str(i.get("command", ""))
        words = [m.group() for m in WORD.finditer(command)] + [m.group() for m in PATH.finditer(command)]
        return any(inside(w, cwd) for w in words)
    paths = [str(i[k]) for k in ("file_path", "path", "notebook_path") if i.get(k)]
    if any(inside(p, cwd) for p in paths):
        return True
    if any(os.path.realpath(os.path.expanduser(p)) == SETTINGS for p in paths):
        if tool == "Write":
            return HOOK not in str(i.get("content", ""))
        edits = [i, *(i.get("edits") or [])]
        before = "".join(str(e.get("old_string", "")) for e in edits)
        after = "".join(str(e.get("new_string", "")) for e in edits)
        return HOOK in before and HOOK not in after
    return False


try:
    call = json.load(sys.stdin)
    hit = refuse(call.get("tool_name"), call.get("tool_input") or {}, call.get("cwd"))
except Exception:
    hit = False
if hit:
    print(f"claudestra: a session may not touch claudestra's config ({CONFIG}) or its guard; use claudestra's commands", file=sys.stderr)
    sys.exit(2)
'''


def folders(config: Path) -> list[str]:
    """The config folder as the rules name it: the default for every user, and this one where it is elsewhere."""
    config = config.absolute()
    p = config.parts
    default = len(p) == 5 and p[1] == "home" and p[3:] == (".config", "claudestra")
    return [DEFAULT] if default else [DEFAULT, str(config)]


def rules(config: Path) -> list[str]:
    return [f"{tool}(/{folder}/**)" for folder in folders(config) for tool in TOOLS]


def settings_path(fs: ClaudeFS) -> Path:
    return fs.root / "settings.json"


def guard_path(config: Path) -> Path:
    return config.absolute() / GUARD


def _python() -> str:
    """This Python, by the name that stays put: a venv's `python`, which `python3` beside it also is. Which of the
    two `sys.executable` names depends on how the venv was made, and a reinstall can change it."""
    exe = Path(sys.executable)
    plain = exe.with_name("python")
    return str(plain) if exe.name != "python" and plain.exists() and plain.resolve() == exe.resolve() else str(exe)


def hook_command(config: Path) -> str:
    """The hook as the settings run it: this Python, isolated and without site, so it starts quickly."""
    return shlex.join([_python(), "-I", "-S", str(guard_path(config))])


def _is_ours(entry, config: Path) -> bool:
    """A PreToolUse entry that runs the guard as claudestra writes it, with this Python by any of its names."""
    if not isinstance(entry, dict) or entry.get("matcher") != MATCHER or len(entry.get("hooks") or []) != 1:
        return False
    hook = entry["hooks"][0]
    if not isinstance(hook, dict) or hook.get("type") != "command" or not isinstance(hook.get("command"), str):
        return False
    try:
        argv = shlex.split(hook["command"])
    except ValueError:
        return False
    return (
        len(argv) == 4
        and argv[1:] == ["-I", "-S", str(guard_path(config))]
        and Path(argv[0]).resolve() == Path(sys.executable).resolve()
    )


def _runs(entry: object, guard: Path) -> bool:
    """Whether a PreToolUse entry names the guard's file, however it runs it: one claudestra wrote, now or earlier."""
    return isinstance(entry, dict) and str(guard) in json.dumps(entry)


def hook_entry(config: Path) -> dict:
    return {"matcher": MATCHER, "hooks": [{"type": "command", "command": hook_command(config)}]}


def managed_files() -> list[Path]:
    """The managed-settings files, in the order Claude Code reads them."""
    return [MANAGED / "managed-settings.json", *sorted(MANAGED.glob("managed-settings.d/*.json"))]


def read_settings(path: Path) -> dict:
    """A Claude Code settings file as its JSON object, empty where there is no file; one that cannot be read as an
    object is refused."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"cannot read {path}: {e}") from e
    if not isinstance(data, dict):
        raise Refused(f"{path} does not hold a JSON object")
    return data


def _obj(where: dict, key: str, what: str) -> dict:
    v = where.setdefault(key, {})
    if not isinstance(v, dict):
        raise Refused(f"{what} in the settings is not an object")
    return v


def _list(where: dict, key: str, what: str) -> list:
    v = where.setdefault(key, [])
    if not isinstance(v, list):
        raise Refused(f"{what} in the settings is not a list")
    return v


def _add(where: dict, key: str, items: list[str], what: str, out: list[str]) -> None:
    have = _list(where, key, what)
    for item in items:
        if item not in have:
            have.append(item)
            out.append(f"    {what}: {item}")


def _set_hook(settings: dict, config: Path, out: list[str]) -> None:
    """claudestra's PreToolUse entry, found by the guard's path and replaced if it differs; the rest kept."""
    entries = _list(_obj(settings, "hooks", "hooks"), "PreToolUse", "hooks.PreToolUse")
    want, guard = hook_entry(config), guard_path(config)
    if [e for e in entries if _runs(e, guard)] == [want]:
        return
    entries[:] = without_ours(entries, lambda e: _runs(e, guard), [want])
    out.append(f"    hooks.PreToolUse: {want['hooks'][0]['command']}, on {MATCHER}")


@dataclass(frozen=True)
class Install:
    """What putting the guard in place takes: `guard.py` written, where it is missing or stale, and the user's
    settings written with the guard added, where `added` names anything."""

    path: Path  # the user's settings
    settings: dict  # what they hold with the guard added
    added: tuple[str, ...]  # what that adds, line by line
    guard: Path
    stale: bool

    @property
    def needed(self) -> bool:
        return bool(self.added) or self.stale

    def describe(self) -> list[str]:
        if not self.needed:
            return [f"the guard is in place: {self.path} and {self.guard}"]
        out = [f"would write {self.guard}"] if self.stale else []
        return out + ([f"would add to {self.path}:", *self.added] if self.added else [])


def plan(fs: ClaudeFS, config: Path) -> Install:
    """The user's settings with the guard added, and what changes (nothing if all is in place)."""
    path = settings_path(fs)
    settings = copy.deepcopy(read_settings(path))
    added: list[str] = []
    _add(_obj(settings, "permissions", "permissions"), "deny", rules(config), "permissions.deny", added)
    _set_hook(settings, config, added)
    sandbox = settings.get("sandbox")
    if isinstance(sandbox, dict) and sandbox.get("enabled") is True:
        hidden = _obj(sandbox, "filesystem", "sandbox.filesystem")
        for key in ("denyRead", "denyWrite"):
            _add(hidden, key, [str(config.absolute())], f"sandbox.filesystem.{key}", added)
        _add(sandbox, "excludedCommands", list(COMMANDS), "sandbox.excludedCommands", added)
    guard = guard_path(config)
    return Install(path, settings, tuple(added), guard, not guard.is_file() or guard.read_text() != GUARD_SOURCE)


def install(plan: Install) -> None:
    if plan.stale:  # the guard first, so that the hook never names a file that is not there
        plan.guard.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(plan.guard, GUARD_SOURCE)
    if plan.added:
        plan.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(plan.path, json.dumps(plan.settings, indent=2) + "\n")


def managed(config: Path) -> list[str]:
    """The drop-in for managed settings, and how the user installs it as root."""
    drop_in = {"permissions": {"deny": rules(config)}, "hooks": {"PreToolUse": [hook_entry(config)]}}
    return [
        "managed settings cannot be changed by any session, but need root. Run `claudestra install guard` first,",
        "which writes the hook this names, then install the drop-in:",
        f"  sudo install -D -m 644 /dev/stdin {DROP_IN} <<'EOF'",
        *json.dumps(drop_in, indent=2).splitlines(),
        "EOF",
    ]


def missing(fs: ClaudeFS, config: Path) -> list[str]:
    """What of the guard is in neither the user's settings nor managed settings, or is out of date."""
    sources = [settings_path(fs), *managed_files()]
    have: set[str] = set()
    hooked = False
    for path in sources:
        try:
            data = read_settings(path)
        except Refused:
            continue
        perms, hooks = data.get("permissions"), data.get("hooks")
        if isinstance(perms, dict) and isinstance(perms.get("deny"), list):
            have.update(r for r in perms["deny"] if isinstance(r, str))
        if isinstance(hooks, dict) and any(_is_ours(e, config) for e in hooks.get("PreToolUse") or []):
            hooked = True
    out = [r for r in rules(config) if r not in have]
    if not hooked:
        out.append("the PreToolUse hook")
    guard = guard_path(config)
    if not guard.is_file() or guard.read_text() != GUARD_SOURCE:
        out.append(f"{guard} as claudestra writes it")
    return out


@dataclass(frozen=True)
class Uninstall:
    """What taking the guard out takes: the user's settings written without it, where they hold any of it, and
    `guard.py` removed, where it exists."""

    path: Path
    settings: dict | None  # the user's settings without the guard; None where they hold none of it
    guard: Path | None  # guard.py, where there is one

    def orders(self) -> list[str]:
        """Each thing it does, as an order: "take …", "remove …"."""
        out = [f"take the guard's rules and hook out of {self.path}"] if self.settings is not None else []
        return out + ([f"remove {self.guard}"] if self.guard else [])


def root_owned() -> list[str]:
    """What an uninstall leaves, since it is root's to remove: the managed drop-in."""
    return [f"{DROP_IN} is root's: remove it with `sudo rm {DROP_IN}`"] if DROP_IN.exists() else []


def plan_uninstall(fs: ClaudeFS, config: Path) -> Uninstall:
    """The user's settings without the guard (its deny rules, its hook, and what it added to the sandbox),
    everything else there kept, and `guard.py` to remove. Managed settings are root's, and are only named."""
    path = settings_path(fs)
    settings = read_settings(path)
    before = json.dumps(settings, sort_keys=True)
    perms = settings.get("permissions")
    if isinstance(perms, dict) and isinstance(perms.get("deny"), list):
        perms["deny"] = without_ours(perms["deny"], rules(config).__contains__)
    hooks = settings.get("hooks")
    if isinstance(hooks, dict) and isinstance(hooks.get("PreToolUse"), list):
        g = guard_path(config)
        hooks["PreToolUse"] = without_ours(hooks["PreToolUse"], lambda e: _runs(e, g))
    sandbox = settings.get("sandbox")
    if isinstance(sandbox, dict):
        fs_ = sandbox.get("filesystem")
        for key in ("denyRead", "denyWrite"):
            if isinstance(fs_, dict) and isinstance(fs_.get(key), list):
                fs_[key] = [p for p in fs_[key] if p != str(config.absolute())]
        if isinstance(sandbox.get("excludedCommands"), list):
            sandbox["excludedCommands"] = [x for x in sandbox["excludedCommands"] if x not in COMMANDS]
    g = guard_path(config)
    changed = json.dumps(settings, sort_keys=True) != before
    return Uninstall(path, settings if changed else None, g if g.exists() else None)


def uninstall(plan: Uninstall) -> None:
    if plan.settings is not None:
        atomic_write_text(plan.path, json.dumps(plan.settings, indent=2) + "\n")
    if plan.guard:
        plan.guard.unlink()
