"""The commands about claudestra itself, this machine as a whole, or the caller: whoami, audit, doctor, log and
autostart. `setup`, `install` and `uninstall` are in setup.py and install.py."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Annotated

import typer
from rich.text import Text

from .. import checks
from ..actions.audit import Audit
from ..actions.doctor import Doctor
from ..actions.fix_audit import FixAudit
from ..actions.install_remote_control import EnableRemoteControl
from ..actions.log import Log
from ..actions.whoami import Whoami
from ..context import Context
from ..ops import remote_control
from ..ops.audit import REPORTS
from ..ops.common import LogEntry
from ..vocabulary import Kind
from . import listing, prompt
from .base import app
from .output import Changes, Shown, offered
from .session import ANY, lifecycle
from .state import Cli
from .ui import ClaudePath, lines, out


@app.command()
def whoami(
    ctx: typer.Context,
    chain: Annotated[
        bool, typer.Option("--chain", help="Also print the process chain claudestra judged the caller by.")
    ] = False,
) -> Shown:
    """The caller, as the process chain shows it, whether it runs under Claude, and what it may do."""
    me = Whoami().perform()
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
        text += [Text(line, style="bold" if "session" in line else "dim") for line in me.described]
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


def _choice(options: Iterable[str]) -> Callable[[str], list[str]]:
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
    result = Audit(reports).perform()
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
    if not Cli.current().options.json:
        for line in text:
            out.print(line)
    changes = Changes()
    changes.one("audit", FixAudit(reports), said=lambda fixed: f"fixed {len(fixed.lines)}")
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
    results = Doctor(names, deep).perform()
    shown = CHECKS.of(results, status=1 if any(r.status == checks.FAIL for r in results) else 0)
    failed = any(r.name == "remote-control" and r.status == checks.FAIL for r in results)
    if Cli.current().options.json or not failed or not _may_offer_remote_control(ctx.obj):
        return shown
    for part in shown.render():  # the checks first, then the offer
        out.print(part)
    if prompt.confirm("Turn Remote Control on for every session (claudestra install remote-control)?"):
        lines(EnableRemoteControl().perform(offered(None)).lines, "green")
        results = [r for r in results if r.name != "remote-control"] + Doctor(["remote-control"]).perform()
    return Shown(CHECKS.of(results).record(), [], 1 if any(r.status == checks.FAIL for r in results) else 0)


CHECK_STYLES = {checks.PASS: "green", checks.WARN: "yellow", checks.FAIL: "bold red", checks.NA: "dim"}
CHECKS: listing.Listing[checks.Result] = listing.Listing(
    [
        listing.Column("", lambda r: Text(r.status, style=CHECK_STYLES[r.status])),
        listing.Column("", lambda r: r.name, style="bold"),
        listing.Column("", lambda r: r.detail, wrap=True, fold=True),
    ],
    lambda r: {"name": r.name, "status": r.status, "detail": r.detail},
    headed=False,
)


def _may_offer_remote_control(c: Context) -> bool:
    """Whether to offer to turn Remote Control on: at the user's terminal, where the user's settings can."""
    return prompt.interactive() and c.subject.kind == Kind.HUMAN and remote_control.effective(c.fs)[0] is not True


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
    c: Context = ctx.obj
    sid = ANY.get(session).id if session else None
    return listing.Listing[LogEntry](
        [
            listing.Column("at", lambda e: e.at[:19].replace("T", " "), style="dim"),
            listing.Column("action", lambda e: e.action),
            listing.Column("session", lambda e: c.name_of(e.subject) or e.subject[:8]),
            listing.Column("by", lambda e: e.caller, wrap=True),
            listing.Column("detail", lambda e: e.detail, wrap=True),
        ],
        lambda e: e.written(),
    ).of(Log(sid, last).perform())


@app.command()
def autostart(ctx: typer.Context, claude: ClaudePath = None) -> Changes:
    """Start this machine's autostart staffers, as trust.yaml lists them; the login unit runs this at login."""
    return lifecycle(ctx.obj, [], stop=False, start=True, autostart=True, claude=claude)
