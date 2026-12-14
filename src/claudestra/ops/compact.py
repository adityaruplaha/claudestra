"""What compacting a session needs that is not an action of its own (actions/session_compact.py): how a
transcript records a compaction, a running session's status, and the channel through which claudestra asks a
session's plugin for a compaction or a records turn.

The channel is three files for each session in `compact/` in claudestra's state folder, each one message of the
protocol defined here, once, as a model: the plugin (plugin/hooks/register.ts) writes `<session>.plugin.json`, a
`Marker`, when its session starts; claudestra writes `<session>.request.json`, a `Request`; the plugin answers in
`<session>.answer.json`, an `Answer` under the request's id. Every message claudestra writes carries the protocol's
number. claudestra reads the plugin's messages in the protocols it knows, each brought to this one as it is read
(`_current`), and no other: a plugin speaking another protocol counts as not loaded, which a restart of its session
puts right. The plugin's types for the three are written from these models (plugin/generate.py).
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from .. import portable
from ..claude_fs import ClaudeFS
from ..context import Context
from ..errors import Refused
from ..versions import version_key
from ..vocabulary import Reply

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


# --- the channel's messages ----------------------------------------------------------------------------------------

PROTOCOL = 1  # goes up with any change to a message that the other side must know of


class Message(BaseModel):
    """What every message of the channel carries."""

    model_config = ConfigDict(frozen=True)

    protocol: int = PROTOCOL


class Marker(Message):
    """Written by the plugin when its session starts: the session's process, and the plugin's version."""

    pid: int
    version: str


class Request(Message):
    """Written by claudestra: compact the session, after a turn in which it brings its records up to date
    (`records`) and however little its context holds (`force`); or with `compact` false, give that turn alone."""

    id: str
    instructions: str = ""  # what the summary should keep, as /compact takes it
    records: bool
    force: bool
    by: str  # who asked, as the session is told
    compact: bool = True


class Answer(Message):
    """Written by the plugin, under the request's id: what it is doing about it, and why where it is not."""

    id: str
    outcome: Reply
    reason: str | None = None


MESSAGES = (Marker, Request, Answer)


def _json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# The first plugin of the first format that gives the records turn alone, which a stop asks for.
RECORDS_ALONE = version_key("0.5.2")


def _current(raw: dict, model: type[Message]) -> dict | None:
    """A message of the plugin's as this protocol has it, from a protocol claudestra reads; None from any other.
    The first format, which the plugins of releases 0.5.2 to 0.6.2 write, names no protocol and has protocol 1's
    fields. A marker in it from an older plugin counts as no plugin, since that one compacts where a stop asks for
    the records turn alone."""
    if "protocol" not in raw:
        if model is Marker and version_key(str(raw.get("version"))) < RECORDS_ALONE:
            return None
        raw = raw | {"protocol": 1}
    return raw if raw["protocol"] == PROTOCOL else None


def _read[M: Message](path: Path, model: type[M]) -> M | None:
    """The message in the file, or None where there is none, it is half written, or it is of a protocol claudestra
    does not read."""
    raw = _json(path)
    current = _current(raw, model) if raw is not None else None
    if current is None:
        return None
    try:
        return model.model_validate(current)
    except ValidationError:
        return None


def speaks(sid: str, pid: int) -> bool:
    """Whether claudestra's plugin is loaded in the session's run with this pid, and speaks a protocol claudestra
    reads."""
    marker = _read(requests() / f"{sid}.plugin.json", Marker)
    return marker is not None and marker.pid == pid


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
        pid = (_json(f) or {}).get("pid")
        if not isinstance(pid, int) or not (proc / str(pid)).exists():
            gone.append(f)
    for f in folder.glob("*.answer.json"):
        if now - f.stat().st_mtime > ANSWER_DAYS * 86400:
            gone.append(f)
    for f in gone:
        f.unlink()
    return gone


ANSWER_WAIT = 30.0  # seconds for the plugin to take up a request
POLL = 0.5  # seconds between two looks for its answer


class Unanswered(Refused):
    """The session's plugin was asked, and gave no answer in time."""


def answer(sid: str, rid: str) -> Answer | None:
    """The plugin's latest answer to request `rid`, once it has given one."""
    a = _read(requests() / f"{sid}.answer.json", Answer)
    return a if a is not None and a.id == rid else None


def ask(sid: str, instructions: str, records: bool, force: bool, compact: bool = True) -> Answer:
    """Ask the session's plugin, in the caller's name, to compact it, wait for the plugin to take the request up,
    and take the request back; returns the plugin's first answer, or refuses (`Unanswered`) where none came in
    `ANSWER_WAIT`. With `records`, the plugin first has the session bring its open items and state file up to
    date; with `force`, it compacts however little the context holds. Without `compact`, it gives the records
    turn alone, answers that it is recording, and answers again under the same id once the turn has ended."""
    c = Context.current()
    folder = requests()
    folder.mkdir(parents=True, exist_ok=True)
    prune()
    request = Request(
        id=secrets.token_hex(8),
        instructions=instructions,
        records=records,
        force=force,
        by=c.subject.describe(),
        compact=compact,
    )
    (folder / f"{sid}.answer.json").unlink(missing_ok=True)
    asked = folder / f"{sid}.request.json"
    portable.atomic_write_text(asked, request.model_dump_json())
    try:
        first = c.clock.wait_until(lambda: answer(sid, request.id), ANSWER_WAIT, POLL)
    finally:
        asked.unlink(missing_ok=True)  # a request the plugin has not taken up by now is not left for it
    if first is None:
        raise Unanswered(f"claudestra's plugin in {sid} did not answer in {ANSWER_WAIT:g}s")
    return first
