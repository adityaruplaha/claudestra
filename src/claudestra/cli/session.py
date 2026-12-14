"""`claudestra session`: any session, on the staff or not. Read it (list, show, summary, peek, wait), run it in
claudestra's tmux (start, stop, restart, type, attach, compact), begin one (spawn), refile or rename it (move,
rename), and move it between machines (send, fetch). Staffers are named by their names on the staff; any other
session by its ID."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..actions.session_attach import Attach
from ..actions.session_compact import Compact
from ..actions.session_fetch import Fetch
from ..actions.session_list import List
from ..actions.session_move import Move
from ..actions.session_peek import Peek
from ..actions.session_rename import Rename
from ..actions.session_send import Send
from ..actions.session_show import Show
from ..actions.session_spawn import Spawn
from ..actions.session_start import Start
from ..actions.session_stop import Stop
from ..actions.session_summary import Summary
from ..actions.session_type import Type
from ..actions.session_wait_idle import WaitIdle
from ..context import Context
from ..errors import Refused
from ..ops import claude_version
from ..portable import given_folder
from ..schema import LaunchSettings
from ..session import Session, Staffer
from ..trust import tilde
from ..vocabulary import Effort, Kind
from . import listing, prompt, select, ui
from .base import session_app
from .output import Changes, Shown
from .state import Cli
from .ui import (
    ClaudePath,
    CompactAtStop,
    CopyMemory,
    Force,
    StopTimeout,
    claude_to_run,
    fail,
    label,
    state_text,
    when,
    where,
)

ANY = select.Sessions()


ANY_MANY = select.Sessions(many=True, help="Sessions, as for one; picked at a terminal.")


@session_app.command("list")
def ls_cmd(ctx: typer.Context) -> Shown:
    """Every session on this machine, staffers first, then running ones."""
    c: Context = ctx.obj
    found = List().perform()
    home = c.fs.home
    newest = claude_version.current()

    def m(s):
        return found.metrics.get(s.session_id)

    sessions = listing.Listing(
        [
            listing.Column("session", lambda s: listing.short_id(s.session_id)),
            listing.Column("name", lambda s: listing.name(label(s))),
            listing.Column("state", state_text),
            listing.Column("claude", lambda s: listing.claude_version(s.runs, newest)),
            listing.Column("folder", lambda s: where(s, home)),
            listing.Column("size", lambda s: listing.amount(m(s) and m(s).size_bytes, "B")),
            listing.Column("context", lambda s: listing.amount(m(s) and m(s).context_tokens)),
            listing.Column("compacted", lambda s: compacted(m(s))),
            listing.Column("age", lambda s: listing.ago(m(s) and m(s).started)),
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
            **listing.running_version(s.runs, newest),
            **(m(s).record() if m(s) else {}),
        },
        title=f"{c.machine.hostname}: {found.total} sessions, {found.running} running",
    )
    unwritten = [  # counted as running, so shown: a session that has not written a transcript yet
        (
            (
                listing.short_id(r.session_id),
                listing.name(r.name),
                Text(f"{r.kind} {r.status or ''} (pid {r.pid}), no transcript yet".replace("  ", " "), style="yellow"),
                listing.claude_version([r], newest),
                tilde(r.cwd, home) if r.cwd else "-",
                "-",
                "",
            ),
            {
                "session": r.session_id,
                "name": r.name,
                "folder": r.cwd,
                "state": f"{r.kind} {r.status or ''}".strip(),
                **listing.running_version([r], newest),
                "transcript": False,
            },
        )
        for r in found.unwritten
    ]
    return sessions.of([s.record for s in found.sessions], unwritten)


def compacted(m) -> Text:
    """How many times a session was compacted, and how long ago the last was: `3, 5h ago`."""
    if m is None:
        return Text("-", style="dim")
    if not m.compactions:
        return Text("0", style="dim")
    return Text(f"{m.compactions}, {listing.ago(m.last_compaction).plain} ago")


@session_app.command()
def show(ctx: typer.Context, session: Annotated[str | None, ANY.argument] = None) -> Shown:
    """One session in full."""
    found = ANY.get(session)
    info = Show(found).perform()
    s = found.record
    newest = claude_version.current()
    if s.runs:
        info["claude_versions"] = listing.running_version(s.runs, newest)["claude_versions"]
        info["outdated"] = claude_version.outdated(s.runs, newest)
    rows = []
    for k, v in info.items():
        if v in (None, [], {}, ""):
            continue
        if isinstance(v, dict):
            v = "\n".join(f"{kk}: {vv}" for kk, vv in v.items())
        elif isinstance(v, list):
            v = "\n".join(str(x) for x in v)
        if k == "outdated":
            v = f"yes, {newest} is installed" if v else "no"
        rows.append(
            (
                k.replace("_", " "),
                state_text(s)
                if k == "state"
                else listing.claude_version(s.runs, newest)
                if k == "claude_versions"
                else Text(
                    str(v), style="red" if k == "drop_in_problem" or (k == "outdated" and info["outdated"]) else ""
                ),
            )
        )
    return Shown(info, [listing.fields(rows)])


@session_app.command()
def summary(
    ctx: typer.Context,
    sessions: Annotated[list[str] | None, ANY_MANY.argument] = None,
    reply_chars: Annotated[int, typer.Option(help="How much of the last reply to show.")] = 1500,
) -> Shown:
    """Is a session finished? Its typed prompts, what was relayed, and its last reply."""
    c: Context = ctx.obj
    rows, text = [], []
    for session in ANY_MANY.get(sessions):
        sm = Summary(session, reply_chars=reply_chars).perform()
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
        text += [
            Text(s.session_id, style="cyan") + Text(f"  {s.name or '(untitled)'}  ", style="bold") + state_text(s),
            Text(where(s, c.fs.home), style="dim"),
            Text(
                f"{len(sm.typed)} typed prompts; relayed: "
                + (", ".join(f"{n} {k}" for k, n in sorted(sm.relayed.items())) or "none")
            ),
            *(Text("> ", style="bold green") + Text(p[:220]) for p in sm.typed),
            Text("last reply: ", style="bold") + Text(sm.last_reply[:reply_chars].replace("\n", " ")),
            Text(""),
        ]
    return Shown(rows, text)


STARTABLE = select.Sessions(
    running=False, here=True, many=True, help="Staffers' names, or any session's ID; picked at a terminal."
)


ResumedEffort = Annotated[
    Effort | None,
    typer.Option(
        "--effort", help="How hard it thinks from this start on, as claude --effort takes it; default: as it was."
    ),
]


STOPPABLE = select.Sessions(running=True, many=True, help="Running sessions, by name or ID; picked at a terminal.")


RESTARTABLE = select.Sessions(here=True, many=True, help="Sessions, by name or ID; picked at a terminal.")


RUNNING = select.Sessions(running=True)


BUSY = select.Sessions(running=True, many=True, help="Running sessions, by name or ID; picked at a terminal.")


COMPACTABLE = select.Sessions(here=True)


SPAWN_IN = select.Folder(message="Spawn it in which folder?", help="The folder it works in; asked for at a terminal.")


LINE = select.FreeText("Text:", "the line to type")


def _sessions(c: Context, refs: list[str], autostart: bool, chooser: select.Sessions | None = None) -> list[Session]:
    """The sessions named, or this machine's autostart staffers, or those picked at a terminal."""
    if autostart:
        if refs:
            raise fail("autostart takes no names")
        found: list[Session] = [Staffer.find(sid) for sid in c.trust.autostart(c.machine.hostname)]
        if not found:
            raise fail(f"trust.yaml autostarts nothing on {c.machine.hostname}")
        return found
    return (chooser or RESTARTABLE).get(refs or None)


def _may_restart(s: Session) -> bool:
    try:
        Stop(s).authorize()
        Start(s).authorize()
    except Refused:
        return False
    return True


def _outdated(c: Context, names: list[str], exe: str) -> tuple[list[Session], set[str]]:
    """The sessions named, and every running staffer on a Claude Code older than `exe`'s that the caller may
    restart; the IDs of the latter. Another's staffer is not found, rather than found and refused."""
    newest = claude_version.of(exe)
    if newest is None:
        raise Refused(f"{exe} --version gives no version, so which sessions are outdated is not known")
    named = RESTARTABLE.get(names) if names else []
    seen = {s.id for s in named}
    found = [
        x
        for s in c.model.sessions.values()
        if s.staff_file and s.session_id not in seen and claude_version.outdated(s.runs, newest)
        if _may_restart(x := Session(s.session_id))
    ]
    return named + found, {s.id for s in found}


def lifecycle(
    c: Context,
    names: list[str],
    *,
    stop: bool,
    start: bool,
    force: bool = False,
    autostart: bool = False,
    claude: str | None = None,
    compact: bool | None = None,
    timeout: float = 600.0,
    outdated: bool = False,
    recent_minutes: float = 10.0,
    effort: Effort | None = None,
) -> Changes:
    caller = c.subject
    if caller.kind == Kind.LOGIN and not (autostart and start and not stop):
        raise Refused("the login unit only runs `claudestra autostart`")
    chooser = RESTARTABLE if stop and start else STOPPABLE if stop else STARTABLE
    exe = claude_to_run(caller.kind, claude) if start else ""
    settings = LaunchSettings(effort=effort)
    guarded: set[str] = set()  # found by --outdated rather than named, so left alone if written recently
    if outdated:
        sessions, guarded = _outdated(c, names, exe)
        if not sessions:
            changes = Changes()
            changes.say(
                Text(f"no running staffer is on a Claude Code older than {claude_version.of(exe)}", style="green")
            )
            return changes
    else:
        sessions = _sessions(c, names, autostart, chooser)
    verb = "restart" if stop and start else "stop" if stop else "start"

    def steps(s: Session) -> list:
        recent = recent_minutes if s.id in guarded else None
        stopping = Stop(s, force=force, compact=compact, timeout=timeout, recent_minutes=recent)
        return ([stopping] if stop else []) + ([Start(s, settings=settings)] if start else [])

    def name(s: Session) -> str:
        return c.name_of(s.id) or s.id

    # Every session's plan first, as every changing command shows it; a restart's start is planned once
    # its stop has run, so only the stop is shown for it.
    changes = Changes()
    ready = [(s, plan) for s in sessions if (plan := changes.plan(name(s), steps(s)[0])) is not None]
    if not ready or not changes.confirm(f"{verb.capitalize()} {', '.join(name(s) for s, _ in ready)}?"):
        return changes
    for s, plan in ready:
        first, *rest = steps(s)
        if changes.run(name(s), first, plan):
            for action in rest:
                changes.then(name(s), action)
    return changes


@session_app.command()
def start(
    ctx: typer.Context,
    sessions: Annotated[list[str] | None, STARTABLE.argument] = None,
    claude: ClaudePath = None,
    effort: ResumedEffort = None,
) -> Changes:
    """Start sessions in claudestra's tmux session: staffers by name, any other session (the user only) by ID."""
    return lifecycle(ctx.obj, sessions or [], stop=False, start=True, claude=claude, effort=effort)


@session_app.command()
def stop(
    ctx: typer.Context,
    sessions: Annotated[list[str] | None, STOPPABLE.argument] = None,
    force: Force = False,
    compact: CompactAtStop = False,
    timeout: StopTimeout = 600.0,
) -> Changes:
    """Stop sessions running in claudestra's tmux; their conversations are kept. A running staffer first brings
    its records up to date in a turn of its own; with --compact, or the user's `compact-when` set to
    `every-stop`, it is compacted after that turn."""
    return lifecycle(
        ctx.obj, sessions or [], stop=True, start=False, force=force, compact=compact or None, timeout=timeout
    )


@session_app.command()
def restart(
    ctx: typer.Context,
    sessions: Annotated[list[str] | None, RESTARTABLE.argument] = None,
    claude: ClaudePath = None,
    force: Force = False,
    compact: CompactAtStop = False,
    timeout: StopTimeout = 600.0,
    outdated: Annotated[
        bool,
        typer.Option(
            "--outdated",
            help="Also every running staffer on a Claude Code older than the one a start would run.",
        ),
    ] = False,
    recent_minutes: Annotated[
        float,
        typer.Option(
            "--recent-minutes",
            help="With --outdated, leave alone a staffer it found whose session was written this recently.",
        ),
    ] = 10.0,
    effort: ResumedEffort = None,
) -> Changes:
    """Stop, then start; the stop is `session stop`'s, records turn included. With --outdated, every running staffer
    on an older Claude Code than the one a start would run is restarted too, except one written within
    --recent-minutes, which may be in use."""
    return lifecycle(
        ctx.obj,
        sessions or [],
        stop=True,
        start=True,
        force=force,
        claude=claude,
        compact=compact or None,
        timeout=timeout,
        outdated=outdated,
        recent_minutes=recent_minutes,
        effort=effort,
    )


@session_app.command("type")
def type_(
    ctx: typer.Context,
    session: Annotated[str | None, RUNNING.argument] = None,
    text: Annotated[
        str | None, typer.Argument(help="One line to type; Enter is pressed after it.", show_default=False)
    ] = None,
) -> Changes:
    """Type a line into a session running in claudestra's tmux and press Enter (the user's, a device scope's, or its manager's)."""
    c: Context = ctx.obj
    s = RUNNING.get(session)
    text = LINE.get(text)
    changes = Changes()
    changes.one(c.name_of(s.id) or s.id, Type(s, text=text), said="typed")
    return changes


@session_app.command()
def peek(
    ctx: typer.Context,
    session: Annotated[str | None, RUNNING.argument] = None,
    lines: Annotated[int, typer.Option("--lines", "-l", help="How many lines of its screen to show.")] = 40,
) -> Shown:
    """Show the screen of a session running in claudestra's tmux, without attaching (anyone)."""
    s = RUNNING.get(session)
    screen = Peek(s, lines).perform()
    return Shown(screen, [Text(line) for line in screen])


@session_app.command("wait")
def wait_(
    ctx: typer.Context,
    sessions: Annotated[list[str] | None, BUSY.argument] = None,
    timeout: Annotated[float, typer.Option("--timeout", "-t", help="Seconds to wait before giving up.")] = 3600.0,
) -> Shown:
    """Wait until sessions are idle, or have stopped; exits 1 if any is still busy at the timeout (anyone)."""
    picked = BUSY.get(sessions)
    c: Context = ctx.obj
    done = WaitIdle(picked, timeout).perform()
    return Shown(
        [{"session": sid, "name": c.name_of(sid), "state": how} for sid, how in done.items()],
        [Text(f"{how:<9} {c.name_of(sid) or sid}", style="green") for sid, how in done.items()],
    )


@session_app.command()
@ui.text_only
def attach(
    ctx: typer.Context,
    session: Annotated[str | None, select.Windows().argument] = None,
) -> None:
    """Attach to claudestra's tmux session, at one session's window (the user only). Ctrl-b d detaches."""
    c: Context = ctx.obj
    Attach().authorize()  # before any question: it is the user's alone
    sid = select.Windows().get(session)
    Attach(session_id=sid, name=c.name_of(sid) if sid else None).perform()


@session_app.command()
def compact(
    ctx: typer.Context,
    session: Annotated[str | None, COMPACTABLE.argument] = None,
    instructions: Annotated[
        str, typer.Argument(help="What the summary should keep, as /compact takes it.", show_default=False)
    ] = "",
    timeout: Annotated[float, typer.Option(help="Seconds to wait for the compaction.")] = 600.0,
    claude: ClaudePath = None,
    force: Annotated[
        bool, typer.Option("--force", help="Compact a running session however little its context holds.")
    ] = False,
) -> Changes:
    """Compact a session. A running one is asked through claudestra's plugin, which has it bring its records up
    to date first, or has /compact typed into it; a stopped one is resumed in claudestra's tmux to compact and
    stopped again, which the plan warns against."""
    c: Context = ctx.obj
    s = COMPACTABLE.get(session)
    if s.running_pid is None:
        claude_to_run(c.subject.kind, claude)
    changes = Changes()
    changes.one(c.name_of(s.id) or s.id, Compact(s, instructions=instructions, timeout=timeout, force=force))
    return changes


@session_app.command()
def spawn(
    ctx: typer.Context,
    folder: Annotated[Path | None, SPAWN_IN.argument] = None,
    prompt: Annotated[str | None, typer.Option("--prompt", help="Its first prompt: the brief.")] = None,
    name: Annotated[str | None, typer.Option("--name", help="Its name, shown and used to reach it.")] = None,
    staff: Annotated[bool, typer.Option("--staff", help="Hire it into the folder, as a specialist.")] = False,
    description: Annotated[str | None, typer.Option("--description", help="What it works on, with --staff.")] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="The model it runs on, as claude --model takes it; default: claude's.")
    ] = None,
    effort: Annotated[
        Effort | None,
        typer.Option("--effort", help="How hard it thinks, as claude --effort takes it; default: claude's."),
    ] = None,
    claude: ClaudePath = None,
) -> Changes:
    """Begin a new session in a folder, in claudestra's tmux (the user's, anywhere; a device scope's, anywhere on its machine; a manager's, inside its folder)."""
    c: Context = ctx.obj
    folder = SPAWN_IN.get(folder)
    claude_to_run(c.subject.kind, claude)
    action = Spawn(
        folder=folder,
        prompt=prompt,
        name=name,
        staff=staff,
        description=description,
        settings=LaunchSettings(model=model, effort=effort),
    )
    changes = Changes()
    changes.one(name or str(folder), action)
    return changes


STOPPED = select.Sessions(running=False, here=True)


HERE = select.Sessions(here=True)


MOVE_TO = select.Folder(
    message="Move it to which folder?", help="The folder to refile it under; asked for at a terminal."
)


NEW_NAME = select.FreeText("New name:", "the new name")


@session_app.command()
def move(
    ctx: typer.Context,
    session: Annotated[str | None, STOPPED.argument] = None,
    folder: Annotated[Path | None, MOVE_TO.argument] = None,
    src: Annotated[
        Path | None,
        typer.Option("--from", help="The folder the session is filed under, where its slug alone cannot tell."),
    ] = None,
    exact: Annotated[
        bool,
        typer.Option("--exact", help="Rewrite only the launch folder's cwd, leaving work in its subfolders as it was."),
    ] = False,
    copy_memory: CopyMemory = False,
) -> Changes:
    """Refile a stopped session under FOLDER on this machine, as if it had always run there."""
    c: Context = ctx.obj
    s = STOPPED.get(session)
    dest = MOVE_TO.get(folder)
    frm = given_folder(src) if src else None
    changes = Changes()
    action = Move(s, dest=dest, src=frm, exact=exact, copy_memory=copy_memory)
    changes.one(c.name_of(s.id) or s.id, action, said="moved")
    return changes


@session_app.command()
def rename(
    ctx: typer.Context,
    session: Annotated[str | None, HERE.argument] = None,
    name: Annotated[str | None, typer.Argument(help="The new name.", show_default=False)] = None,
) -> Changes:
    """Rename a session as /rename does inside one; one running in claudestra's tmux has /rename typed into it. A staffer's staff file follows."""
    c: Context = ctx.obj
    s = HERE.get(session)
    old = c.name_of(s.id) or s.id
    name = NEW_NAME.get(name, s.name or "")
    changes = Changes()
    changes.one(old, Rename(s, name=name), said="renamed")
    return changes


SENDABLE = select.Sessions(running=False, here=True)


OTHER = select.Machines(help="The other machine, as trust.yaml names it; picked at a terminal.")


FETCHABLE = select.Staffers(help="The session's full ID, or a staffer that works on HOST; picked at a terminal.")


@session_app.command()
def send(
    ctx: typer.Context,
    session: Annotated[str | None, SENDABLE.argument] = None,
    host: Annotated[str | None, OTHER.argument] = None,
    dest: Annotated[
        str | None, typer.Option("--to", help="The folder on HOST; default: the staffer's staff file.")
    ] = None,
    src: Annotated[Path | None, typer.Option("--from", help="The folder the session is filed under here.")] = None,
    copy_memory: CopyMemory = False,
) -> Changes:
    """Move a stopped session from this machine to HOST. The user confirms by typing its ID (docs/architecture.md §6.3)."""
    c: Context = ctx.obj
    s = SENDABLE.get(session)
    there = OTHER.get(host)

    changes = Changes()

    def typed_id() -> bool:  # asked before the lock is taken; --yes does not answer it
        if Cli.current().options.dry:
            return changes.confirm()
        ui.err.print(Text(f"This moves {s.id} off {c.machine.hostname}.", style="bold yellow"))
        try:
            typed = prompt.interactive() and prompt.text("Type the session's full ID to confirm:", "its full ID")
        except prompt.Cancelled:
            typed = ""
        if not typed or typed.strip() != s.id:
            raise fail("refused: the user did not confirm sending this session off this machine")
        return True

    changes.one(
        c.name_of(s.id) or s.id,
        Send(s, host=there, dest=dest, src=src, copy_memory=copy_memory),
        said="sent; the copy here is in the trash",
        style="",
        confirm=typed_id,
    )
    return changes


@session_app.command()
def fetch(
    ctx: typer.Context,
    session: Annotated[str | None, FETCHABLE.argument] = None,
    host: Annotated[str | None, OTHER.argument] = None,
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
) -> Changes:
    """Move a stopped session from HOST to this machine: its full ID, or a staffer that works there (the user only)."""
    c: Context = ctx.obj
    there = OTHER.get(host)
    asked = session.strip() if session else None
    sid = FETCHABLE.where(on=there, message=f"Which staffer on {there}?").get(asked)
    action = Fetch(sid, host=there, src=src, dest=given_folder(dest) if dest else None, copy_memory=copy_memory)
    changes = Changes()
    changes.one(c.name_of(sid) or sid, action, said="fetched; the copy there is in its trash")
    return changes
