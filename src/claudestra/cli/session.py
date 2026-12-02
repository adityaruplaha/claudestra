"""`claudestra session`: any session, on the staff or not. Read it (list, show, summary, peek, wait), run it in
claudestra's tmux (start, stop, restart, type, attach, compact), begin one (spawn), refile or rename it (move,
rename), and move it between machines (send, fetch). Staffers are named by their names on the staff; any other
session by its ID."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import questionary
import typer
from rich.table import Table
from rich.text import Text

from ..actions.session_list import List
from ..caller import Refused
from ..portable import given_folder
from ..session import Session
from ..trust import tilde
from . import listing, select, ui
from .base import FS_CHECKS, Ctx, refusing, session_app
from .ui import (
    AsJson,
    ClaudePath,
    CopyMemory,
    Dry,
    Force,
    Socket,
    Yes,
    claude_to_run,
    confirmed,
    err,
    fail,
    go_ahead,
    interactive,
    label,
    lines,
    out,
    outcome,
    refused,
    state_text,
    when,
    where,
)

ANY = select.Sessions()


ANY_MANY = select.Sessions(many=True, help="Sessions, as for one; picked at a terminal.")


@session_app.command("list")
def ls_cmd(ctx: typer.Context, as_json: AsJson = False) -> None:
    """Every session on this machine, staffers first, then running ones."""
    c: Ctx = ctx.obj
    found = refusing(List().perform)
    home = c.fs.home
    sessions = listing.Listing(
        [
            listing.Column("session", lambda s: listing.short_id(s.session_id)),
            listing.Column("name", lambda s: listing.name(label(s))),
            listing.Column("state", state_text),
            listing.Column("folder", lambda s: where(s, home)),
            listing.Column("last active", lambda s: when(s.mtime), style="dim"),
            listing.Column("", lambda s: listing.tags(c, s.session_id, s)),
        ],
        lambda s: {
            "session": s.session_id,
            "name": s.name,
            "staffer": s.staff_file.name if s.staff_file else None,
            "homes": s.homes,
            "folder": str(s.folder) if s.folder else None,
            "state": s.state,
            "scope": c.trust.scope(s.session_id),
            "tags": sorted(c.trust.tags(s.folder, s.homes[0] if s.homes else None, s.session_id)),
            "last_active": when(s.mtime),
        },
        title=f"{c.machine.hostname}: {found.total} sessions, {found.running} running",
    )
    unwritten = [  # counted as running, so shown: a session that has not written a transcript yet
        (
            (
                listing.short_id(r.session_id),
                listing.name(r.name),
                Text(f"{r.kind} {r.status or ''} (pid {r.pid}), no transcript yet".replace("  ", " "), style="yellow"),
                tilde(r.cwd, home) if r.cwd else "-",
                "-",
                "",
            ),
            {
                "session": r.session_id,
                "name": r.name,
                "folder": r.cwd,
                "state": f"{r.kind} {r.status or ''}".strip(),
                "transcript": False,
            },
        )
        for r in found.unwritten
    ]
    sessions.print([s.record for s in found.sessions], as_json, unwritten)


@session_app.command()
def show(ctx: typer.Context, session: ANY.arg = None, as_json: AsJson = False) -> None:
    """One session in full."""
    session = ANY.get(session)
    info = refusing(session.show().perform)
    s = session.record
    if as_json:
        print(json.dumps(info, indent=2, default=str))
        return
    t = Table.grid(padding=(0, 2))
    t.add_column(style="bold", no_wrap=True)
    t.add_column(overflow="fold")
    for k, v in info.items():
        if v in (None, [], {}, ""):
            continue
        if isinstance(v, dict):
            v = "\n".join(f"{kk}: {vv}" for kk, vv in v.items())
        elif isinstance(v, list):
            v = "\n".join(str(x) for x in v)
        t.add_row(
            k.replace("_", " "),
            state_text(s) if k == "state" else Text(str(v), style="red" if k == "drop_in_problem" else ""),
        )
    out.print(t)


@session_app.command()
def summary(
    ctx: typer.Context,
    sessions: ANY_MANY.arg = None,
    reply_chars: Annotated[int, typer.Option(help="How much of the last reply to show.")] = 1500,
    as_json: AsJson = False,
) -> None:
    """Is a session finished? Its typed prompts, what was relayed, and its last reply."""
    c: Ctx = ctx.obj
    picked = ANY_MANY.get(sessions)
    if as_json:
        rows = []
        for session in picked:
            sm = refusing(session.summary(reply_chars).perform)
            s = session.record
            rows.append(
                {
                    "session": s.session_id,
                    "name": s.name,
                    "state": s.state,
                    "typed": sm.typed,
                    "relayed": sm.relayed,
                    "last_reply": sm.last_reply[:reply_chars],
                }
            )
        print(json.dumps(rows, indent=2))
        return
    for session in picked:
        sm = refusing(session.summary(reply_chars).perform)
        s = session.record
        out.rule(
            Text(s.session_id, style="cyan") + Text(f"  {s.name or '(untitled)'}  ", style="bold") + state_text(s),
            align="left",
        )
        out.print(Text(where(s, c.fs.home), style="dim"))
        out.print(
            f"{len(sm.typed)} typed prompts; relayed: "
            + (", ".join(f"{n} {k}" for k, n in sorted(sm.relayed.items())) or "none")
        )
        for p in sm.typed:
            out.print(Text("> ", style="bold green") + Text(p[:220]))
        out.print(Text("last reply: ", style="bold") + Text(sm.last_reply[:reply_chars].replace("\n", " ")))
        out.print()


STARTABLE = select.Sessions(
    running=False, here=True, many=True, help="Staffers' names, or any session's ID; picked at a terminal."
)


STOPPABLE = select.Sessions(running=True, many=True, help="Running sessions, by name or ID; picked at a terminal.")


RESTARTABLE = select.Sessions(here=True, many=True, help="Sessions, by name or ID; picked at a terminal.")


RUNNING = select.Sessions(running=True)


BUSY = select.Sessions(running=True, many=True, help="Running sessions, by name or ID; picked at a terminal.")


COMPACTABLE = select.Sessions(here=True)


SPAWN_IN = select.Folder(message="Spawn it in which folder?", help="The folder it works in; browsed to at a terminal.")


LINE = select.Text("Text:", "the line to type")


def _sessions(c: Ctx, refs: list[str], autostart: bool, chooser: select.Sessions | None = None) -> list[Session]:
    """The sessions named, or this machine's autostart staffers, or those picked at a terminal."""
    if autostart:
        if refs:
            raise fail("autostart takes no names")
        found = [c.staffer(sid) for sid in c.trust.autostart(c.machine.hostname)]
        if not found:
            raise fail(f"trust.yaml autostarts nothing on {c.machine.hostname}")
        return found
    return (chooser or RESTARTABLE).get(refs or None)


def lifecycle(
    c: Ctx,
    names: list[str],
    dry: bool,
    force: bool,
    socket: str | None,
    do_stop: bool,
    do_start: bool,
    yes: bool,
    autostart: bool = False,
    claude: str | None = None,
) -> None:
    caller = c.act(["pid-files", "proc-start", "slug-rule"])
    if caller.kind == "login" and not (autostart and do_start and not do_stop):
        raise fail("refused: the login unit only runs `claudestra autostart`")
    chooser = RESTARTABLE if do_stop and do_start else STOPPABLE if do_stop else STARTABLE
    sessions = _sessions(c, names, autostart, chooser)
    exe = claude_to_run(caller.kind, claude, socket) if do_start else ""
    verb = "restart" if do_stop and do_start else "stop" if do_stop else "start"

    def steps(s: Session) -> list:
        return ([s.stop(force, socket)] if do_stop else []) + ([s.start(exe, socket)] if do_start else [])

    def show(plan: list[str]) -> bool:  # print the plan, and do not run it
        for line in plan:
            out.print(outcome(line))
        return False

    # Every session's plan first, as every changing command shows it; a restart's start is planned once
    # its stop has run, so only the stop is shown for it.
    failed, ready = False, []
    for s in sessions:
        try:
            steps(s)[0].perform(show)
            ready.append(s)
        except Refused as e:
            err.print(Text(f"refused   {c.name_of(s.id) or s.id}: {e}", style="bold red"))
            failed = True
    if dry or not ready:
        if dry:
            out.print(Text("dry run; nothing changed", style="dim"))
        raise typer.Exit(1 if failed else 0)
    confirmed(yes, dry, f"{verb.capitalize()} {', '.join(c.name_of(s.id) or s.id for s in ready)}?")
    compacting = do_stop and _compact_first(c, yes)
    for s in ready:
        if compacting and s.on_staff and s.running_pid is not None:
            _compact(c, s, socket)
        for action in steps(s):
            try:
                if (line := action.perform()) is not None:
                    out.print(outcome(line))
            except Refused as e:
                err.print(Text(f"refused   {c.name_of(s.id) or s.id}: {e}", style="bold red"))
                failed = True
                break
    raise typer.Exit(1 if failed else 0)


def _compact_first(c: Ctx, yes: bool) -> bool:
    """Whether to compact a running staffer before stopping it: the user's `compact-before-stop`, asked at a
    terminal where it is `ask` or not chosen; off a terminal, `ask` is the session's to put to the user first."""
    from ..ops import preferences

    try:
        choice = preferences.load(c.trust.config).get("compact-before-stop")
    except Refused:
        choice = None
    if choice in ("always", "never"):
        return choice == "always"
    return interactive() and not yes and bool(questionary.confirm("Compact each running staffer first?").ask())


def _compact(c: Ctx, s: Session, socket: str | None) -> None:
    """Compact a running staffer before it stops, through claudestra's plugin; a refusal, such as a context too
    small to be worth it, is said and the stop goes on, since compacting is there to save cost, not to guard."""
    try:
        for line in s.compact("", socket=socket).perform() or []:
            out.print(outcome(line))
    except Refused as e:
        out.print(Text(f"not compacted  {c.name_of(s.id) or s.id}: {e}", style="dim"))


@session_app.command()
def start(
    ctx: typer.Context,
    sessions: STARTABLE.arg = None,
    claude: ClaudePath = None,
    dry: Dry = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Start sessions in claudestra's tmux session: staffers by name, any other session (the user only) by ID."""
    lifecycle(ctx.obj, sessions or [], dry, False, socket, False, True, yes, False, claude)


@session_app.command()
def stop(
    ctx: typer.Context,
    sessions: STOPPABLE.arg = None,
    dry: Dry = False,
    force: Force = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Stop sessions running in claudestra's tmux; their conversations are kept."""
    lifecycle(ctx.obj, sessions or [], dry, force, socket, True, False, yes)


@session_app.command()
def restart(
    ctx: typer.Context,
    sessions: RESTARTABLE.arg = None,
    claude: ClaudePath = None,
    dry: Dry = False,
    force: Force = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Stop, then start."""
    lifecycle(ctx.obj, sessions or [], dry, force, socket, True, True, yes, claude=claude)


@session_app.command("type")
def type_(
    ctx: typer.Context,
    session: RUNNING.arg = None,
    text: Annotated[
        str | None, typer.Argument(help="One line to type; Enter is pressed after it.", show_default=False)
    ] = None,
    dry: Dry = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Type a line into a session running in claudestra's tmux and press Enter (the user's, a device scope's, or its manager's)."""
    s = RUNNING.get(session)
    text = LINE.get(text)
    refusing(lambda: s.type(text, socket).perform(go_ahead(yes, dry)))
    if not dry:
        out.print(Text("typed", style="green"))


@session_app.command()
def peek(
    ctx: typer.Context,
    session: RUNNING.arg = None,
    lines: Annotated[int, typer.Option("--lines", "-l", help="How many lines of its screen to show.")] = 40,
    socket: Socket = None,
) -> None:
    """Show the screen of a session running in claudestra's tmux, without attaching (anyone)."""
    from ..actions.session_peek import Peek

    s = RUNNING.get(session)
    for line in refusing(Peek(s, lines, socket).perform):
        print(line)


@session_app.command("wait")
def wait_(
    ctx: typer.Context,
    sessions: BUSY.arg = None,
    timeout: Annotated[float, typer.Option("--timeout", "-t", help="Seconds to wait before giving up.")] = 3600.0,
) -> None:
    """Wait until sessions are idle, or have stopped; exits 1 if any is still busy at the timeout (anyone)."""
    from ..actions.session_wait_idle import WaitIdle

    picked = BUSY.get(sessions)
    c: Ctx = ctx.obj
    for sid, how in refusing(WaitIdle(picked, timeout).perform).items():
        out.print(Text(f"{how:<9} {c.name_of(sid) or sid}", style="green"))


@session_app.command()
def attach(
    ctx: typer.Context,
    session: select.Windows().arg = None,
    socket: Socket = None,
) -> None:
    """Attach to claudestra's tmux session, at one session's window (the user only). Ctrl-b d detaches."""
    c: Ctx = ctx.obj
    refusing(lambda: c.attach(socket).authorize())  # before any question: it is the user's alone
    sid = select.Windows(socket=socket).get(session)
    refusing(lambda: c.attach(socket, sid, c.name_of(sid) if sid else None).perform())


@session_app.command()
def compact(
    ctx: typer.Context,
    session: COMPACTABLE.arg = None,
    instructions: Annotated[
        str, typer.Argument(help="What the summary should keep, as /compact takes it.", show_default=False)
    ] = "",
    timeout: Annotated[float, typer.Option(help="Seconds to wait for the compaction.")] = 600.0,
    claude: ClaudePath = None,
    force: Annotated[
        bool, typer.Option("--force", help="Compact a running session however little its context holds.")
    ] = False,
    dry: Dry = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Compact a session. A running one is asked through claudestra's plugin, which has it bring its records up
    to date first, or has /compact typed into it; a stopped one is resumed in claudestra's tmux to compact and
    stopped again, which the plan warns against."""
    c: Ctx = ctx.obj
    caller = c.act(["pid-files", "proc-start", "slug-rule"])
    s = COMPACTABLE.get(session)
    exe = claude_to_run(caller.kind, claude, socket) if s.running_pid is None else ""
    action = s.compact(exe, instructions, timeout, socket, force)
    for line in refusing(lambda: action.perform(go_ahead(yes, dry))) or []:
        out.print(outcome(line))


@session_app.command()
def spawn(
    ctx: typer.Context,
    folder: SPAWN_IN.arg = None,
    prompt: Annotated[str | None, typer.Option("--prompt", help="Its first prompt: the brief.")] = None,
    name: Annotated[str | None, typer.Option("--name", help="Its name, shown and used to reach it.")] = None,
    staff: Annotated[bool, typer.Option("--staff", help="Hire it into the folder, as a specialist.")] = False,
    description: Annotated[str | None, typer.Option("--description", help="What it works on, with --staff.")] = None,
    claude: ClaudePath = None,
    dry: Dry = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Begin a new session in a folder, in claudestra's tmux (the user's, anywhere; a device scope's, anywhere on its machine; a manager's, inside its folder)."""
    c: Ctx = ctx.obj
    caller = c.act(["pid-files", "proc-start", "remote-control"])
    folder = SPAWN_IN.get(folder)
    action = c.spawn(folder, claude_to_run(caller.kind, claude, socket), prompt, name, staff, description, socket)
    for line in (refusing(lambda: action.perform(go_ahead(yes, dry))) or "").splitlines():
        out.print(outcome(line) if not line.startswith("session ") else Text(line, style="bold"))


STOPPED = select.Sessions(running=False, here=True)


HERE = select.Sessions(here=True)


MOVE_TO = select.Folder(
    message="Move it to which folder?", help="The folder to refile it under; browsed to at a terminal."
)


NEW_NAME = select.Text("New name:", "the new name")


@session_app.command()
def move(
    ctx: typer.Context,
    session: STOPPED.arg = None,
    folder: MOVE_TO.arg = None,
    src: Annotated[
        Path | None,
        typer.Option("--from", help="The folder the session is filed under, where its slug alone cannot tell."),
    ] = None,
    exact: Annotated[
        bool,
        typer.Option("--exact", help="Rewrite only the launch folder's cwd, leaving work in its subfolders as it was."),
    ] = False,
    copy_memory: CopyMemory = False,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Refile a stopped session under FOLDER on this machine, as if it had always run there."""
    c: Ctx = ctx.obj
    c.act(FS_CHECKS)
    s = STOPPED.get(session)
    dest = MOVE_TO.get(folder)
    frm = given_folder(src) if src else None
    refusing(lambda: s.move(dest, frm, exact, copy_memory).perform(go_ahead(yes, dry)))
    if not dry:
        out.print(Text("moved", style="green"))


@session_app.command()
def rename(
    ctx: typer.Context,
    session: HERE.arg = None,
    name: Annotated[str | None, typer.Argument(help="The new name.", show_default=False)] = None,
    dry: Dry = False,
    yes: Yes = False,
    socket: Socket = None,
) -> None:
    """Rename a session as /rename does inside one; one running in claudestra's tmux has /rename typed into it. A staffer's staff file follows."""
    c: Ctx = ctx.obj
    c.act(FS_CHECKS)
    s = HERE.get(session)
    name = NEW_NAME.get(name, s.name or "")

    refusing(lambda: s.rename(name, socket).perform(go_ahead(yes, dry)))
    if not dry:
        out.print(Text("renamed", style="green"))


SENDABLE = select.Sessions(running=False, here=True)


OTHER = select.Machines(help="The other machine, as trust.yaml names it; picked at a terminal.")


FETCHABLE = select.Staffers(help="The session's full ID, or a staffer that works on HOST; picked at a terminal.")


@session_app.command()
def send(
    ctx: typer.Context,
    session: SENDABLE.arg = None,
    host: OTHER.arg = None,
    dest: Annotated[
        str | None, typer.Option("--to", help="The folder on HOST; default: the staffer's staff file.")
    ] = None,
    src: Annotated[Path | None, typer.Option("--from", help="The folder the session is filed under here.")] = None,
    copy_memory: CopyMemory = False,
    dry: Dry = False,
) -> None:
    """Move a stopped session from this machine to HOST. The user confirms by typing its ID (docs/architecture.md §6.3)."""
    c: Ctx = ctx.obj
    c.act(FS_CHECKS)
    s = SENDABLE.get(session)
    host = OTHER.get(host)

    def typed_yes(plan: list[str]) -> bool:  # asked before the lock is taken
        lines(plan)
        if dry:
            return False
        out.print(Text(f"This moves {s.id} off {c.machine.hostname}.", style="bold yellow"))
        typed = ui.interactive() and (questionary.text("Type the session's full ID to confirm:").ask() or "").strip()
        if typed != s.id:
            raise refused(Refused("the user did not confirm sending this session off this machine"))
        return True

    if refusing(lambda: s.send(host, dest, src, copy_memory).perform(typed_yes)) is not None:
        out.print(Text("sent; the copy here is in the trash", style="green"))


@session_app.command()
def fetch(
    ctx: typer.Context,
    session: FETCHABLE.arg = None,
    host: OTHER.arg = None,
    src: Annotated[
        str | None,
        typer.Option(
            "--from", help="The folder on HOST the session is filed under; default: the staffer's staff file."
        ),
    ] = None,
    dest: Annotated[
        Path | None, typer.Option("--to", file_okay=False, help="The folder here; default: the staffer's staff file.")
    ] = None,
    copy_memory: CopyMemory = False,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Move a stopped session from HOST to this machine: its full ID, or a staffer that works there (the user only)."""
    c: Ctx = ctx.obj
    c.act(FS_CHECKS)
    host = OTHER.get(host)
    session = FETCHABLE.where(on=host, message=f"Which staffer on {host}?").get(session.strip() if session else None)
    action = c.fetch(session, host, src, given_folder(dest) if dest else None, copy_memory)
    if refusing(lambda: action.perform(go_ahead(yes, dry))) is not None:
        out.print(Text("fetched; the copy there is in its trash", style="green"))
