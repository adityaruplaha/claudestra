"""How far a session's conversation has grown, for `session list` and `session show`: the figures that show a
session due for a rotation (docs/design.md). Read-only, apart from a cache of its own.

A full pass over every transcript would take seconds on a machine with gigabytes of them, so nothing here
parses a whole transcript. Its size is the file's, its start the first timestamp near the top, the context in
use the last main-conversation response's token counts near the end, and its compactions are found by a scan
of the raw bytes for the record a compaction leaves. Claude Code only appends to a transcript, compactions
included, so what a scan found is kept in `metrics.json` in claudestra's state folder, by transcript, and
the next scan reads only what was appended since. A transcript that was replaced (`session move` rewrites one
through a new file, usually at a new path), that shrank, or whose bytes before where the last scan ended are
no longer the ones it read, is scanned again from the start.
"""

from __future__ import annotations

import contextlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from ..claude_fs import ClaudeFS
from . import common
from .compact import BOUNDARY

CHUNK = 1 << 24
HEAD = 64 * 1024  # the window read around a compaction's record
START_LIMIT = 16 * 1024 * 1024  # how far the first timestamp is looked for
EDGE = 64


@dataclass
class Scan:
    """What a scan of one transcript found, as cached: up to `size` bytes of the file with inode `ino`."""

    ino: int
    size: int
    compactions: int = 0
    last_offset: int | None = None  # where the last compaction's record is
    last_compaction: str | None = None  # its timestamp
    started: str | None = None
    edge: str = ""  # the last EDGE bytes it read, in hex: a rewrite in place changes them


@dataclass
class Metrics:
    size_bytes: int
    started: str | None  # the first timestamp in the transcript
    compactions: int
    last_compaction: str | None
    since_compaction_bytes: int  # what the transcript grew by since the last compaction, or since it began
    context_tokens: int | None  # the context in use at the last response of the main conversation

    def record(self) -> dict:
        return asdict(self)


def _cache_file() -> Path:
    return common.STATE_DIR / "metrics.json"


def _load() -> dict[str, dict]:
    try:
        raw = json.loads(_cache_file().read_text())
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _save(cache: dict[str, dict]) -> None:
    """Write the cache whole, through a temporary file; a lost race only costs the next run a scan."""
    path = _cache_file()
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}")
        tmp.write_text(json.dumps(cache))
        tmp.replace(path)


def _line_at(fh, offset: int) -> dict | None:
    """The record on the line holding byte `offset`."""
    start = max(0, offset - HEAD)
    fh.seek(start)
    window = fh.read(2 * HEAD)
    at = offset - start
    begin = window.rfind(b"\n", 0, at) + 1
    end = window.find(b"\n", at)
    try:
        rec = json.loads(window[begin : end if end >= 0 else None])
    except ValueError:
        return None
    return rec if isinstance(rec, dict) else None


def _edge(fh, size: int) -> str:
    fh.seek(max(0, size - EDGE))
    return fh.read(min(size, EDGE)).hex()


def _first_timestamp(fh) -> str | None:
    """The first timestamp, which may follow many records without one (titles, file snapshots)."""
    fh.seek(0)
    read = 0
    while read < START_LIMIT and (line := fh.readline()):
        read += len(line)
        with contextlib.suppress(ValueError):
            rec = json.loads(line)
            if isinstance(rec, dict) and isinstance(ts := rec.get("timestamp"), str):
                return ts
    return None


def scan(transcript: Path, before: Scan | None) -> Scan:
    """Scan what was appended since `before`, or the whole transcript if it shrank or was replaced."""
    st = transcript.stat()
    with transcript.open("rb") as fh:
        if (
            before is None
            or before.ino != st.st_ino
            or before.size > st.st_size
            or _edge(fh, before.size) != before.edge
        ):
            before = Scan(st.st_ino, 0, started=_first_timestamp(fh))
        found = Scan(**asdict(before))
        found.size = st.st_size
        overlap = len(BOUNDARY) - 1
        pos = max(0, before.size - overlap)  # a record cut by the last scan's end is found now
        fh.seek(pos)
        tail = b""
        while chunk := fh.read(CHUNK):
            buf, base = tail + chunk, pos - len(tail)
            i = buf.find(BOUNDARY)
            while i >= 0:
                if base + i >= before.size:
                    found.compactions += 1
                    found.last_offset = base + i
                i = buf.find(BOUNDARY, i + 1)
            pos += len(chunk)
            tail = buf[-overlap:]
        found.edge = _edge(fh, found.size)
        if found.last_offset is not None and found.last_offset != before.last_offset:
            rec = _line_at(fh, found.last_offset)
            found.last_compaction = rec.get("timestamp") if rec else None
    return found


TAILS = (256 * 1024, 4 * 1024 * 1024)  # the end read for the last response, then further back if it is not there


def context_tokens(fs: ClaudeFS, transcript: Path) -> int | None:
    """The context in use as of the main conversation's last response: its input, cached and output tokens."""
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
    for nbytes in TAILS:
        for rec in reversed(fs.tail_records(transcript, nbytes)):
            msg = rec.get("message")
            if rec.get("type") != "assistant" or rec.get("isSidechain") or not isinstance(msg, dict):
                continue
            if isinstance(usage := msg.get("usage"), dict):
                return sum(v for k in keys if isinstance(v := usage.get(k), int))
    return None


def measure(fs: ClaudeFS, transcripts: list[Path]) -> dict[Path, Metrics]:
    """The metrics of each transcript that can be read, scanning only what each grew by since last time."""
    cache, out, changed = _load(), {}, False
    for path in transcripts:
        key = str(path)
        try:
            before = Scan(**cache[key]) if isinstance(cache.get(key), dict) else None
        except TypeError:
            before = None
        try:
            found = scan(path, before)
        except OSError:
            continue
        if before is None or found != before:
            cache[key], changed = asdict(found), True
        out[path] = Metrics(
            size_bytes=found.size,
            started=found.started,
            compactions=found.compactions,
            last_compaction=found.last_compaction,
            since_compaction_bytes=found.size - (found.last_offset or 0),
            context_tokens=context_tokens(fs, path),
        )
    if changed:
        live = {str(p) for p in transcripts}
        _save({k: v for k, v in cache.items() if k in live or Path(k).exists()})
    return out
