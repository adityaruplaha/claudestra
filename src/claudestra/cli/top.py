"""The commands about claudestra itself, this machine as a whole, or the caller: whoami, audit, doctor, log and
autostart. `setup`, `install` and `uninstall` are in setup.py and install.py."""

from __future__ import annotations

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
from ..vocabulary import Kind
from .base import Ctx, app, refusing
from .output import Changes, Shown
from .session import ANY, lifecycle
from .ui import OPTIONS, ClaudePath, Socket, go_ahead, interactive, lines, out


@app.command()
def whoami(
    ctx: typer.Context,
    chain: Annotated[
        bool, typer.Option("--chain", help="Also print the process chain claudestra judged the caller by.")
    ] = False,
) -> Shown:
    """The caller, as the process chain shows it, whether it runs under Claude, and what it may do."""
    c: Ctx = ctx.obj
    me = refusing(Whoami().perform)
    sub = me.subject
    record = {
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
    }
    text: list = []
    if chain:
        text += [Text(line, style="bold" if "session" in line else "dim") for line in describe_chain(c.fs)]
    text.append(Text(sub.describe(), style="bold"))
    if me.chain:  # restricted mode is announced before every command; here, every Claude process found
        text.append(Text("Claude processes in the chain, nearest first:", style="bold"))
        text += [Text("    " + p.describe()) for p in me.chain]
    if sub.kind == Kind.FOLDER:
        text.append(
            Text(f"folder: {sub.folder}") if sub.folder else Text(f"folder: none, because {sub.note}", style="red")
        )
    if me.managed_by is not None:
        text.append(Text("managed by: ", style="bold") + Text(me.managed_by))
    for verb, names in me.may.items():
        text.append(
            Text(f"may run {verb} on: ", style="bold")
            + Text(", ".join(names) or "nothing", style="green" if names else "dim")
        )
    text.append(Text("may spawn and hire: ", style="bold") + Text(me.spawn_in))
    return Shown(record, text)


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
) -> Shown | Changes:
    """What needs attention: forks, subagent copies, links, redirects, orphans, stale state. Read-only but for --fix,
    whose result is the fix's."""
    result = refusing(Audit(reports).perform)
    found = sum(len(fs) for fs in result.values())
    text: list = []
    for name, findings in result.items():
        text.append(
            Text(f"{name:<10} ", style="bold")
            + (Text("none", style="green") if not findings else Text(str(len(findings)), style="bold yellow"))
        )
        text += [Text("    ") + Text(f.subject, style="cyan") + Text(f"  {f.detail}") for f in findings]
    record = {
        n: [{"subject": f.subject, "detail": f.detail, "kind": type(f).__name__} for f in fs]
        for n, fs in result.items()
    }
    if not fix:
        return Shown(record, text, 1 if found else 0)
    if not OPTIONS.json:
        for line in text:
            out.print(line)
    changes = Changes()
    changes.one("audit", FixAudit(reports), said=lambda fixed: f"fixed {len(fixed or [])}")
    return changes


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
) -> Shown:
    """Check on this machine every fact about Claude Code's files that claudestra relies on (docs/architecture.md §3)."""
    results = refusing(Doctor(names, deep).perform)
    style = {checks.PASS: "green", checks.WARN: "yellow", checks.FAIL: "bold red", checks.NA: "dim"}
    t = Table(box=None, show_header=False, pad_edge=False)
    t.add_column(no_wrap=True)
    t.add_column(style="bold", no_wrap=True)
    t.add_column(overflow="fold")
    for r in results:
        t.add_row(Text(r.status, style=style[r.status]), r.name, r.detail)
    text: list = [t]
    if (
        not OPTIONS.json
        and any(r.name == "remote-control" and r.status == checks.FAIL for r in results)
        and _may_offer_remote_control(ctx.obj)
    ):
        out.print(t)  # the checks first, then the offer
        text = []
        if questionary.confirm("Turn Remote Control on for every session (claudestra install remote-control)?").ask():
            c: Ctx = ctx.obj
            lines(refusing(lambda: c.enable_remote_control().perform(go_ahead(True, False))) or [], "green")
            results = [r for r in results if r.name != "remote-control"] + refusing(Doctor(["remote-control"]).perform)
    return Shown(
        [{"name": r.name, "status": r.status, "detail": r.detail} for r in results],
        text,
        1 if any(r.status == checks.FAIL for r in results) else 0,
    )


def _may_offer_remote_control(c: Ctx) -> bool:
    """Whether to offer to turn Remote Control on: at the user's terminal, where the user's settings can."""
    return interactive() and c.subject.kind == Kind.HUMAN and remote_control.effective(c.fs)[0] is not True


@app.command()
def log(
    ctx: typer.Context,
    session: Annotated[
        str | None,
        typer.Argument(help="Only what was done to this session.", autocompletion=ANY.complete, show_default=False),
    ] = None,
    last: Annotated[int, typer.Option("--last", help="How many entries to show, newest last.")] = 50,
) -> Shown:
    """What claudestra has done on this machine: who did what to which session, and when."""
    from ..actions.log import Log

    c: Ctx = ctx.obj
    sid = ANY.get(session).id if session else None
    entries = refusing(Log(sid, last).perform)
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
    return Shown(entries, [t])


@app.command()
def autostart(ctx: typer.Context, claude: ClaudePath = None, socket: Socket = None) -> Changes:
    """Start this machine's autostart staffers, as trust.yaml lists them; the login unit runs this at login."""
    return lifecycle(ctx.obj, [], False, socket, False, True, True, claude)
