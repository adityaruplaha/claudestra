"""The commands about claudestra itself, this machine as a whole, or the caller: whoami, audit, doctor, log and
autostart. `setup`, `install` and `uninstall` are in setup.py and install.py."""

from __future__ import annotations

import json
from typing import Annotated

import questionary
import typer
from rich.table import Table
from rich.text import Text

from .. import checks
from ..actions.audit import Audit
from ..actions.doctor import Doctor
from ..actions.fix_audit import FixAudit
from ..actions.whoami import Whoami
from ..ops import remote_control
from ..ops.audit import REPORTS
from ..proctree import describe as describe_chain
from .base import Ctx, app, refusing
from .session import ANY, lifecycle
from .ui import (
    AsJson,
    ClaudePath,
    Dry,
    Socket,
    Yes,
    go_ahead,
    interactive,
    lines,
    out,
)


@app.command()
def whoami(
    ctx: typer.Context,
    chain: Annotated[
        bool, typer.Option("--chain", help="Also print the process chain claudestra judged the caller by.")
    ] = False,
    as_json: AsJson = False,
) -> None:
    """The caller, as the process chain shows it, whether it runs under Claude, and what it may do."""
    c: Ctx = ctx.obj
    if as_json:
        me = refusing(Whoami().perform)
        sub = me.subject
        print(
            json.dumps(
                {
                    "kind": sub.kind,
                    "session": sub.session,
                    "name": sub.name,
                    "describe": sub.describe(),
                    "folder": str(sub.folder) if sub.folder else None,
                    "restricted": me.restricted,
                    "chain": [p.describe() for p in me.chain],
                    "managed_by": me.managed_by,
                    "may": me.may,
                    "spawn_and_hire": me.spawn_in,
                },
                indent=2,
            )
        )
        return
    if chain:
        for line in describe_chain(c.fs):
            out.print(Text(line, style="bold" if "session" in line else "dim"))
    me = refusing(Whoami().perform)
    out.print(Text(me.subject.describe(), style="bold"))
    if me.chain:  # restricted mode is announced before every command; here, every Claude process found
        out.print(Text("Claude processes in the chain, nearest first:", style="bold"))
        for p in me.chain:
            out.print(Text("    " + p.describe()))
    if me.subject.kind == "folder":
        out.print(
            Text(f"folder: {me.subject.folder}")
            if me.subject.folder
            else Text(f"folder: none, because {me.subject.note}", style="red")
        )
    if me.managed_by is not None:
        out.print(Text("managed by: ", style="bold") + Text(me.managed_by))
    for verb, names in me.may.items():
        out.print(
            Text(f"may run {verb} on: ", style="bold")
            + Text(", ".join(names) or "nothing", style="green" if names else "dim")
        )
    out.print(Text("may spawn and hire: ", style="bold") + Text(me.spawn_in))


def _choice(options) -> callable:
    return lambda incomplete: [o for o in options if o.startswith(incomplete)]


@app.command()
def audit(
    ctx: typer.Context,
    reports: Annotated[
        list[str] | None,
        typer.Argument(
            help=f"Reports to run: {', '.join(REPORTS)}. Default: all.",
            autocompletion=_choice(REPORTS),
            show_default=False,
        ),
    ] = None,
    fix: Annotated[
        bool,
        typer.Option(
            "--fix", help="Fix the trivial drift found: staffers' staff file names following their sessions' titles."
        ),
    ] = False,
    dry: Dry = False,
    yes: Yes = False,
    as_json: AsJson = False,
) -> None:
    """What needs attention: forks, subagent copies, links, redirects, orphans, stale state. Read-only."""
    found = 0
    result = refusing(Audit(reports).perform)
    if as_json and not fix:
        print(
            json.dumps(
                {
                    n: [{"subject": f.subject, "detail": f.detail, "kind": type(f).__name__} for f in fs]
                    for n, fs in result.items()
                },
                indent=2,
            )
        )
        raise typer.Exit(1 if any(result.values()) else 0)
    for name, findings in result.items():
        found += len(findings)
        out.print(
            Text(f"{name:<10} ", style="bold")
            + (Text("none", style="green") if not findings else Text(str(len(findings)), style="bold yellow"))
        )
        for f in findings:
            out.print(Text("    ") + Text(f.subject, style="cyan") + Text(f"  {f.detail}"))
    if fix:
        fixed = refusing(lambda: FixAudit(reports).perform(go_ahead(yes, dry)))
        if fixed:
            out.print(Text(f"fixed {len(fixed)}", style="green"))
            return
    raise typer.Exit(1 if found else 0)


@app.command()
def doctor(
    ctx: typer.Context,
    names: Annotated[
        list[str] | None,
        typer.Argument(
            help=f"Checks to run: {', '.join(checks.CHECKS)}. Default: all.",
            autocompletion=_choice(checks.CHECKS),
            show_default=False,
        ),
    ] = None,
    deep: Annotated[
        bool, typer.Option("--deep", help="Read every record of every transcript, not only heads and tails.")
    ] = False,
    as_json: AsJson = False,
) -> None:
    """Check on this machine every fact about Claude Code's files that claudestra relies on (docs/architecture.md §3)."""
    results = refusing(Doctor(names, deep).perform)
    if as_json:
        print(json.dumps([{"name": r.name, "status": r.status, "detail": r.detail} for r in results], indent=2))
        raise typer.Exit(1 if any(r.status == checks.FAIL for r in results) else 0)
    style = {checks.PASS: "green", checks.WARN: "yellow", checks.FAIL: "bold red", checks.NA: "dim"}
    t = Table(box=None, show_header=False, pad_edge=False)
    t.add_column(no_wrap=True)
    t.add_column(style="bold", no_wrap=True)
    t.add_column(overflow="fold")
    for r in results:
        t.add_row(Text(r.status, style=style[r.status]), r.name, r.detail)
    out.print(t)
    if any(r.name == "remote-control" and r.status == checks.FAIL for r in results) and _offer_remote_control(ctx.obj):
        results = [r for r in results if r.name != "remote-control"] + refusing(Doctor(["remote-control"]).perform)
    raise typer.Exit(1 if any(r.status == checks.FAIL for r in results) else 0)


def _offer_remote_control(c: Ctx) -> bool:
    """At the user's terminal, offer to turn Remote Control on where the user's settings can; whether it did."""
    if not interactive() or c.subject.kind != "human" or remote_control.effective(c.fs)[0] is True:
        return False
    if not questionary.confirm("Turn Remote Control on for every session (claudestra install remote-control)?").ask():
        return False
    lines(refusing(lambda: c.enable_remote_control().perform(go_ahead(True, False))) or [], "green")
    return True


@app.command()
def log(
    ctx: typer.Context,
    session: Annotated[
        str | None,
        typer.Argument(help="Only what was done to this session.", autocompletion=ANY.complete, show_default=False),
    ] = None,
    last: Annotated[int, typer.Option("--last", help="How many entries to show, newest last.")] = 50,
    as_json: AsJson = False,
) -> None:
    """What claudestra has done on this machine: who did what to which session, and when."""
    from ..actions.log import Log

    c: Ctx = ctx.obj
    sid = ANY.get(session).id if session else None
    entries = refusing(Log(sid, last).perform)
    if as_json:
        print(json.dumps(entries, indent=2))
        return
    t = Table(box=None, header_style="bold", pad_edge=False)
    for col in ("at", "action", "session", "by", "detail"):
        t.add_column(col, no_wrap=col in ("at", "action", "session"), style="dim" if col == "at" else None)
    for e in entries:
        subject = str(e.get("subject", ""))
        t.add_row(
            str(e.get("at", ""))[:19].replace("T", " "),
            str(e.get("action", "")),
            c.name_of(subject) or subject[:8],
            str(e.get("caller", "")),
            str(e.get("detail", "")),
        )
    out.print(t)


@app.command()
def autostart(
    ctx: typer.Context, claude: ClaudePath = None, dry: Dry = False, yes: Yes = False, socket: Socket = None
) -> None:
    """Start this machine's autostart staffers, as trust.yaml lists them; the login unit runs this at login."""
    lifecycle(ctx.obj, [], dry, False, socket, False, True, yes, True, claude)
