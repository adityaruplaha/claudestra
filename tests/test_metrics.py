"""How far a session's conversation has grown (ops/metrics): found without a full pass, and scanned again
only where the transcript grew, unless it was replaced or rewritten in place."""

from __future__ import annotations

import json
from pathlib import Path

from claudestra.cli import app
from claudestra.ops import metrics

from conftest import HERE, HUMAN, A, Home, run


def records(folder: Path, compactions: int, tokens: int) -> list[dict]:
    out: list[dict] = [{"type": "custom-title", "customTitle": "one"}]  # no timestamp, as a title's has none
    for i in range(compactions + 1):
        if i:
            out.append({"type": "system", "subtype": "compact_boundary", "timestamp": f"2026-12-0{i}T10:00:00Z"})
        out.append({"type": "user", "cwd": str(folder), "timestamp": f"2026-12-0{i + 1}T09:00:00Z"})
        out.append(
            {
                "type": "assistant",
                "timestamp": f"2026-12-0{i + 1}T09:00:01Z",
                "message": {"usage": {"input_tokens": 1, "cache_read_input_tokens": tokens, "output_tokens": 9}},
            }
        )
    # A subagent's response, and a tool result quoting the record's name, count for nothing.
    out.append({"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 5}}})
    out.append({"type": "user", "message": {"content": 'it said {"subtype":"compact_boundary"}'}})
    return out


def write(path: Path, recs: list[dict], mode: str = "w") -> None:
    with path.open(mode) as f:
        f.writelines(json.dumps(r) + "\n" for r in recs)


def test_metrics_come_from_the_ends_and_a_scan_of_the_bytes(home: Home):
    c = home.acting(HUMAN)
    tr = home.transcript(A, home.folder("w"), records(home.folder("w"), 2, 1000))
    [m] = metrics.measure(c.fs, [tr]).values()
    assert m.compactions == 2 and m.last_compaction == "2026-12-02T10:00:00Z"
    assert m.started == "2026-12-01T09:00:00Z" and m.context_tokens == 1010
    assert m.size_bytes == tr.stat().st_size and 0 < m.since_compaction_bytes < m.size_bytes


def test_only_what_was_appended_is_scanned_unless_the_transcript_was_rewritten(home: Home, monkeypatch):
    c = home.acting(HUMAN)
    folder = home.folder("w")
    tr = home.transcript(A, folder, records(folder, 1, 10))
    metrics.measure(c.fs, [tr])
    write(tr, [{"type": "system", "subtype": "compact_boundary", "timestamp": "2026-12-09T00:00:00Z"}], "a")
    starts: list[int] = []
    scan = metrics.scan
    monkeypatch.setattr(
        metrics, "scan", lambda p, before: starts.append(before.size if before else 0) or scan(p, before)
    )
    [m] = metrics.measure(c.fs, [tr]).values()
    assert m.compactions == 2 and m.last_compaction == "2026-12-09T00:00:00Z" and starts[-1] > 0

    # Rewritten in place, as long as before or longer: the bytes before where the last scan ended differ.
    text = tr.read_text().replace(str(folder), str(folder) + "-moved")
    with tr.open("r+") as f:
        f.write(text)
    [m] = metrics.measure(c.fs, [tr]).values()
    assert m.compactions == 2

    # Replaced through a new file, as `session move` does: a new inode, so scanned from the start.
    new = tr.with_suffix(".tmp")
    write(new, records(folder, 3, 10))
    new.replace(tr)
    [m] = metrics.measure(c.fs, [tr]).values()
    assert m.compactions == 3


def test_session_list_gives_the_metrics(home: Home, as_him):
    folder = home.folder("w")
    home.transcript(A, folder, records(folder, 1, 200_000))
    home.staff_file(A, "one", {HERE: "~/w"})
    r = run(app, [*home.cli_args(), "--json", "session", "list"])
    [row] = [x for x in json.loads(r.output) if x["session"] == A]
    assert row["compactions"] == 1 and row["context_tokens"] == 200_010 and row["started"].startswith("2026-12-01")
    r = run(app, [*home.cli_args(), "session", "list"])
    assert "200K" in r.output and "1, " in r.output
