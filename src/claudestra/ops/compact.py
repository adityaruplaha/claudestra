"""What compacting a session needs that is not an action of its own (actions/compact.py): how a
transcript records a compaction, a running session's status, and the files through which claudestra asks
a session's plugin to compact it.

The plugin (plugin/hooks/register.ts) writes `compact/<session>.plugin.json` when its session starts,
naming the session's pid. To ask it to compact, claudestra writes `compact/<session>.request.json`; the
plugin answers in `compact/<session>.answer.json`, under the request's id, that it is compacting or why
it will not. All three are in claudestra's state folder.
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from .. import portable
from ..claude_fs import ClaudeFS
from ..context import Context
from ..versions import version_key

STARTING = "starting"  # claudestra's word for a run whose pid file gives no status yet
BOUNDARY = b'"compact_boundary"'  # what a transcript records once it is compacted


def requests() -> Path:
    """The folder of the files through which claudestra and its plugin talk about compacting."""
    return Context.current().paths.state / "compact"


def status(fs: ClaudeFS, sid: str) -> str | None:
    """A running session's status in Claude Code's words, as its pid file gives it (`claude_fs.IDLE`, `BUSY`), or
    None if it is not running. Claude Code writes the pid file before the status, so a session just started is
    `STARTING` until it reports."""
    if pid := portable.running_pid(fs.sessions, fs.proc, sid):
        rec = portable.live_pid_record(fs.sessions, fs.proc, pid)
        return (rec.get("status") if rec else None) or STARTING
    return None


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def has_plugin(sid: str, pid: int) -> bool:
    """Whether claudestra's plugin is loaded in the session's run with this pid."""
    marker = _read(requests() / f"{sid}.plugin.json")
    return marker is not None and marker.get("pid") == pid


RECORDS_ALONE = "0.5.2"  # the first plugin that gives the records turn without compacting after it


def records_alone(sid: str, pid: int) -> bool:
    """Whether the plugin loaded in the session's run with this pid gives the records turn alone, with no
    compaction after it, for a session about to be stopped (`ask(..., compact=False)`)."""
    marker = _read(requests() / f"{sid}.plugin.json")
    if marker is None or marker.get("pid") != pid:
        return False
    version = marker.get("version")
    return isinstance(version, str) and version_key(version) >= version_key(RECORDS_ALONE)


ANSWER_DAYS = 1  # how long an answer is kept once given


def prune() -> list[Path]:
    """Remove what no one will read again: a plugin's marker once its process is gone, and an answer a day
    after it was given. The plugin cannot remove files, so claudestra does, whenever it asks. Returns what
    went."""
    folder, gone, proc = requests(), [], Context.current().fs.proc
    if not folder.is_dir():
        return gone
    now = time.time()
    for f in folder.glob("*.plugin.json"):
        pid = (_read(f) or {}).get("pid")
        if not isinstance(pid, int) or not (proc / str(pid)).exists():
            gone.append(f)
    for f in folder.glob("*.answer.json"):
        if now - f.stat().st_mtime > ANSWER_DAYS * 86400:
            gone.append(f)
    for f in gone:
        f.unlink()
    return gone


def ask(sid: str, instructions: str, records: bool, force: bool, by: str, compact: bool = True) -> str:
    """Ask the session's plugin to compact it; returns the request's id. With `records`, the plugin first
    has the session bring its open items and state file up to date; with `force`, it compacts however
    little the context holds. Without `compact`, it gives the records turn alone, answers "recording", and
    answers again, "recorded", once the turn has ended."""
    folder = requests()
    folder.mkdir(parents=True, exist_ok=True)
    prune()
    rid = secrets.token_hex(8)
    (folder / f"{sid}.answer.json").unlink(missing_ok=True)
    body = {
        "id": rid,
        "instructions": instructions,
        "records": records,
        "force": force,
        "by": by,
        "at": portable.now_local(),
    }
    if not compact:
        body["compact"] = False
    portable.atomic_write_text(folder / f"{sid}.request.json", json.dumps(body))
    return rid


def answer(sid: str, rid: str) -> dict | None:
    """The plugin's answer to request `rid`, once it has given one: `{"id", "outcome", "reason"?}`, the
    outcome "compacting" or "skipped", or for the records turn alone "recording" and then "recorded"."""
    a = _read(requests() / f"{sid}.answer.json")
    return a if a is not None and a.get("id") == rid else None


def withdraw(sid: str) -> None:
    """Take back a request the plugin has not taken up."""
    (requests() / f"{sid}.request.json").unlink(missing_ok=True)
