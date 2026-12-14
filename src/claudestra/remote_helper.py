"""Run on the other machine by `claudestra session send` and `claudestra session fetch`, as `python3 - <json>`.

The script is portable.py's source followed by this file's, so the far side runs the same code for
every shared job; it needs neither claudestra nor the same ~/.claude checkout there. It reads and reports,
except for `trash` (moving a sent session's stores to that machine's trash) and `log`. Prints one
JSON object.
"""

import json
import os
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:  # imported in the package; shipped as one script, these are defined above
    from .portable import (
        filed_slug,
        log_line,
        machine_id,
        running_pid,
        sha256,
        state_dir,
        trash_into,
    )


class Here:
    """The machine the helper runs on: the user's home folder there, and its /proc."""

    def __init__(self, home: Path, proc: Path):
        self.home, self.proc = home, proc
        self.root = home / ".claude"
        self.projects = self.root / "projects"


def safe(here: Here, rel: str, reading: bool = False) -> Path:
    """A path inside ~/.claude, never following a symlink at its end; outside any memory folder unless it is
    only read (`--copy-memory` reads and checksums memory, and nothing here ever trashes it)."""
    p = here.root / rel
    # A last part of `..` is not resolved below, so a path holding one is refused outright.
    if (
        ".." in Path(rel).parts
        or not (p.parent.resolve() / p.name).is_relative_to(here.root.resolve())
        or (not reading and "memory" in Path(rel).parts)
    ):
        raise SystemExit(json.dumps({"error": f"refusing {rel}"}))
    return p


def probe(here: Here, args: dict) -> dict:
    sid = args["sid"]
    found = [*sorted(here.projects.glob(f"*/{sid}.jsonl")), *sorted(here.projects.glob(f"*/{sid}"))]
    found += [
        *sorted(here.projects.glob(f"*/{sid}.orphaned-*.jsonl")),
        *sorted(here.projects.glob(f"*/{sid}.jsonl.superseded-*")),
    ]
    stores = [str(p.relative_to(here.root)) for p in found]
    for store in args.get("keyed", []):
        for key in [sid, *args.get("secondary", [])]:
            if (here.root / store / key).exists():
                stores.append(f"{store}/{key}")
    return {
        "hostname": socket.gethostname(),
        "machine_id": machine_id(),
        "home": str(here.home),
        "running": running_pid(here.root / "sessions", here.proc, sid),
        "stores": stores,
        "dirs": {d: os.path.isdir(d) for d in args.get("dirs", [])},
        "filed": {f: filed_slug(here.projects, f) for f in args.get("filed", [])},
    }


def sha(here: Here, args: dict) -> dict:
    return {
        rel: (sha256(p) if (p := safe(here, rel, True)).is_file() and not p.is_symlink() else None)
        for rel in args["files"]
    }


def list_files(here: Here, args: dict) -> dict:
    files, links = [], []
    for rel in args["stores"]:
        p = safe(here, rel, True)
        for f in [p] if p.is_symlink() or not p.is_dir() else sorted(p.rglob("*")):
            if f.is_symlink():
                links.append(str(f.relative_to(here.root)))
            elif f.is_file():
                files.append(str(f.relative_to(here.root)))
    return {"files": files, "links": links}


def trash(here: Here, args: dict) -> dict:
    sid = args["sid"]
    if running_pid(here.root / "sessions", here.proc, sid):
        raise SystemExit(json.dumps({"error": f"{sid} is running here"}))
    items = [
        (rel, safe(here, rel)) for rel in args["stores"] if (here.root / rel).exists() or (here.root / rel).is_symlink()
    ]
    return {
        "entry": trash_into(
            here.root,
            sid,
            items,
            args.get("slug"),
            args.get("title"),
            args.get("reason"),
            args.get("moved_to"),
            moved_by=args.get("moved_by"),
        ).name
    }


def log(here: Here, args: dict) -> dict:
    log_line(state_dir(here.home), args["entry"])
    return {}


ACTIONS = {"probe": probe, "sha": sha, "list": list_files, "trash": trash, "log": log}

if __name__ == "__main__":
    request = json.loads(sys.argv[1])
    print(json.dumps(ACTIONS[request["action"]](Here(Path.home(), Path("/proc")), request)))
