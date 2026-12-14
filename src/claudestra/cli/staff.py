"""`claudestra staff`: the staff, the sessions with a staff file: hire, dismiss, rotate and describe them, their
scope and autostart, a folder here for one that lives elsewhere, and their history."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.text import Text
from rich.tree import Tree

from ..actions.staff_autostart import StaffAutostart
from ..actions.staff_autostart_show import ShowStaffAutostart
from ..actions.staff_describe import Describe
from ..actions.staff_dismiss import Dismiss
from ..actions.staff_hire import Hire
from ..actions.staff_history_add import StaffHistoryAdd
from ..actions.staff_history_list import StaffHistoryList
from ..actions.staff_list import StaffList
from ..actions.staff_local_folder_assign import AssignLocalFolder
from ..actions.staff_local_folder_list_missing import MissingLocalFolders
from ..actions.staff_local_folder_remove import RemoveLocalFolder
from ..actions.staff_rotate import CancelRotation, Rotate
from ..actions.staff_scope import StaffScope
from ..actions.staff_scope_show import ShowStaffScope
from ..context import Context
from ..errors import NeedsDescription
from ..ops import preferences as prefs
from ..schema import LaunchSettings
from ..session import Staffer
from ..trust import StaffFile, tilde
from ..vocabulary import Effort, Scope
from . import listing, prompt, select
from .base import staff_app
from .output import Changes, Shown
from .state import Cli
from .ui import fail

HIRABLE = select.Sessions(staff=False, here=True)


STAFFER = select.Staffers()


DESCRIPTION = select.FreeText("Description:", "what it works on")


REASON = select.FreeText("Reason:", "the reason, with --reason")


OLD_SESSION = select.FreeText("Old session ID:", "the old session's full ID")


def _bound_device(sid: str) -> bool:
    """A device scope, while the user's preference binds device scopes to their own machines."""
    t = Context.current().trust
    return t.scope(sid) == Scope.DEVICE and prefs.device_scopes_bound(t.config)


ELSEWHERE = select.Staffers(  # local-folder assign: a staffer that lives on another machine, but no bound device scope
    keep=lambda sid: sid not in Context.current().model.sessions and not _bound_device(sid),
    help="A staffer whose session lives on another machine; picked at a terminal.",
)


ELSEWHERE_WITH_FOLDER = select.Staffers(
    here=True,
    keep=lambda sid: sid not in Context.current().model.sessions,
    help="A staffer whose session lives on another machine and has a folder here; picked at a terminal.",
)


LOCAL_FOLDER = select.Folder(
    message="Its folder on this machine?", help="Its folder on this machine; asked for at a terminal."
)


@staff_app.command("list")
def staff_list(
    ctx: typer.Context,
    scope: Annotated[
        str | None,
        typer.Option("--scope", help="Only staffers with these scopes: device, folder, or both, comma-separated."),
    ] = None,
    resident: Annotated[bool, typer.Option("--resident", help="Staffers whose session lives on this machine.")] = False,
    non_resident: Annotated[
        bool, typer.Option("--non-resident", help="Staffers whose session lives on another machine.")
    ] = False,
    visitors: Annotated[
        bool, typer.Option("--visitors", help="Staffers that live on another machine and have a folder on this one.")
    ] = False,
    tree: Annotated[bool, typer.Option("--tree", help="Who manages whom on this machine, as a tree.")] = False,
) -> Shown:
    """The staff, on every machine: each staffer's name, session, scope, the machine it lives on and its folder;
    --tree for who manages whom here. The residency filters add to each other."""
    c: Context = ctx.obj
    t_ = c.trust
    scopes = {x.strip() for x in scope.split(",") if x.strip()} if scope is not None else None
    if scopes is not None and (not scopes or not scopes <= set(Scope)):
        raise fail("--scope takes device, folder, or both, comma-separated")
    found = StaffList(
        scopes=frozenset(Scope(x) for x in scopes) if scopes is not None else None,
        resident=resident,
        non_resident=non_resident,
        visitors=visitors,
    ).perform()
    staff, lives_here = found.staff, found.lives_here

    def boss(sf) -> str | None:
        """Who it answers to, on the machine it lives on (`Trust.boss`): None for the user."""
        return found.answers_to[sf.session]

    def session_cell(sf) -> Text:
        """Its session, marked where a rotation waits for its next start."""
        cell = listing.short_id(sf.session)
        return cell + Text("  rotation pending", style="yellow") if sf.pending_rotation else cell

    here = [sf for sf in staff if sf.folder is not None]
    if Cli.current().options.json or not tree:
        return listing.Listing[StaffFile](
            [
                listing.Column("name", lambda sf: listing.name(sf.name)),
                listing.Column("session", session_cell),
                listing.Column("scope", lambda sf: listing.scope(t_.scope(sf.session))),
                listing.Column("lives on", lambda sf: listing.where(c, sf)),
                listing.Column("folder here", lambda sf: listing.local_folder(c, sf), wrap=True),
            ],
            lambda sf: {
                "name": sf.name,
                "session": sf.session,
                "scope": t_.scope(sf.session),
                "resident": sf.session in lives_here,
                "lives_on": listing.lives_on(c, sf),
                "lost": listing.lost(c, sf),
                "rotation_pending": sf.pending_rotation is not None,
                "folder": str(sf.folder) if sf.folder else None,
                "folders": sf.folders,
                "answers_to": boss(sf),
            },
        ).of(staff)
    # --tree
    root = Tree(Text("the user", style="bold"))
    nodes: dict[str | None, Tree] = {None: root}
    pending = list(here)
    while pending:  # parents before children: a boss is placed before those who answer to it
        placed = [sf for sf in pending if boss(sf) in nodes]
        if not placed:  # what is left answers to no one placed, so to the user
            placed = pending
        for sf in placed:
            scope_ = t_.scope(sf.session)
            label = Text(sf.name, style="bold") + Text(
                f"  {scope_ + ' scope, ' if scope_ else ''}{tilde(sf.folder, c.fs.home)}", style="dim"
            )
            b = boss(sf)
            # One that answers to a staffer on another machine; the user is always placed.
            if b is not None and b not in nodes and not t_.resident(sf, lives_here):
                label += Text(f"  lives on {t_.home(sf, lives_here)}, answers to {c.name_of(b) or b[:8]}", style="dim")
            nodes[sf.session] = nodes.get(b, root).add(label)
        pending = [sf for sf in pending if sf not in placed]
    return Shown(None, [root])  # with --json, the list


@staff_app.command()
def hire(
    ctx: typer.Context,
    session: Annotated[str | None, HIRABLE.argument] = None,
    name: Annotated[str | None, typer.Option("--name", help="Its name on the staff; default: its title.")] = None,
    folder: Annotated[
        Path | None,
        typer.Option("--folder", file_okay=False, help="Where it works on this machine; default: where it is filed."),
    ] = None,
    description: Annotated[
        str | None, typer.Option("--description", help="What it works on; asked for at a terminal if not given.")
    ] = None,
) -> Changes:
    """Put a session on the staff, or back on it after a dismissal (the user's; a manager's, into its folder; a device scope's, where no manager is)."""
    s = HIRABLE.get(session)
    action = Hire(s, name=name, folder=folder, description=description)
    try:
        action.check()
    except NeedsDescription:
        if description:
            raise
        action.description = DESCRIPTION.get()
    changes = Changes()
    changes.one(s.name or s.id, action, said="hired; `claudestra staff dismiss` takes it off the staff")
    return changes


@staff_app.command()
def dismiss(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
) -> Changes:
    """Take a staffer off the staff; its session and any scope are kept, and `claudestra staff hire` brings it back."""
    st = Staffer.find(STAFFER.get(staffer))
    changes = Changes()
    changes.one(st.staff_file.name, Dismiss(st), said="dismissed; `claudestra staff hire` brings it back")
    return changes


@staff_app.command()
def rotate(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
    prompt: Annotated[
        str | None,
        typer.Option(
            "--prompt", help="Its brief, after the opening written from its staff file; a session must give one."
        ),
    ] = None,
    recent_minutes: Annotated[
        float, typer.Option("--recent-minutes", help="Refuse a staffer whose session was written this recently.")
    ] = 10.0,
    reason: Annotated[
        str | None, typer.Option("--reason", help="Why, for its history; asked for at a terminal if not given.")
    ] = None,
    cancel: Annotated[bool, typer.Option("--cancel", help="Drop the rotation pending for it.")] = False,
    model: Annotated[
        str | None,
        typer.Option(
            "--model", help="The model its new session runs on, as claude --model takes it; default: claude's."
        ),
    ] = None,
    effort: Annotated[
        Effort | None,
        typer.Option(
            "--effort", help="How hard its new session thinks, as claude --effort takes it; default: claude's."
        ),
    ] = None,
) -> Changes:
    """Log a rotation for a stopped staffer, which its next `session start`, `restart` or `autostart` carries out: a
    new session takes its place, keeping its name, description, folders, scope and autostart, and the old session,
    if it has a transcript here, goes to the trash (as dismiss allows; one with a scope or autostart, the user's).
    A running staffer is refused; logging again replaces the rotation pending, and --cancel drops it."""
    st = Staffer.find(STAFFER.get(staffer))
    changes = Changes()
    if cancel:
        changes.one(st.staff_file.name, CancelRotation(st))
        return changes
    action = Rotate(
        st,
        prompt=prompt,
        reason=REASON.get(reason),
        recent_minutes=recent_minutes,
        settings=LaunchSettings(model=model, effort=effort),
    )
    changes.one(st.staff_file.name, action)
    return changes


@staff_app.command()
def describe(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
    description: Annotated[
        str | None,
        typer.Argument(help="What it works on now; asked for at a terminal if not given.", show_default=False),
    ] = None,
) -> Changes:
    """Change what a staffer works on, as its staff file says (whoever may hire it, and the staffer itself)."""
    st = Staffer.find(STAFFER.get(staffer))
    description = DESCRIPTION.get(description, st.staff_file.description)
    changes = Changes()
    changes.one(st.staff_file.name, Describe(st, description=description), said="described")
    return changes


local_folder_app = staff_app.group(
    "local-folder", "A folder on this machine for a staffer that lives on another (the user's, and a device scope's)."
)


@local_folder_app.command("assign")
def local_folder_assign(
    ctx: typer.Context,
    staffer: Annotated[str | None, ELSEWHERE.argument] = None,
    folder: Annotated[Path | None, LOCAL_FOLDER.argument] = None,
) -> Changes:
    """Give a staffer that lives on another machine a folder on this one, in its staff file."""
    st = Staffer.find(ELSEWHERE.get(staffer))
    folder = LOCAL_FOLDER.get(folder)
    changes = Changes()
    changes.one(
        st.staff_file.name,
        AssignLocalFolder(st, folder=folder),
        said="assigned; `claudestra staff local-folder remove` takes it away",
    )
    return changes


@local_folder_app.command("remove")
def local_folder_remove(
    ctx: typer.Context, staffer: Annotated[str | None, ELSEWHERE_WITH_FOLDER.argument] = None
) -> Changes:
    """Take this machine's folder out of the staff file of a staffer that lives on another machine."""
    st = Staffer.find(ELSEWHERE_WITH_FOLDER.get(staffer))
    changes = Changes()
    changes.one(st.staff_file.name, RemoveLocalFolder(st), said="removed")
    return changes


@local_folder_app.command("list-missing")
def local_folder_list_missing(ctx: typer.Context) -> Shown:
    """The staffers that live on another machine and have no folder on this one; device scopes are left out while
    they are bound to their own machines (`claudestra preferences list`)."""
    c: Context = ctx.obj
    missing = MissingLocalFolders().perform()
    return listing.Listing[StaffFile](
        [
            listing.Column("name", lambda sf: listing.name(sf.name)),
            listing.Column("session", lambda sf: listing.short_id(sf.session)),
            listing.Column("lives on", lambda sf: listing.where(c, sf)),
            listing.Column("folder there", lambda sf: listing.folder_there(c, sf), wrap=True),
        ],
        lambda sf: {"session": sf.session, "name": sf.name, "folders": sf.folders},
        empty="every staffer that lives on another machine has a folder here",
    ).of(missing)


history_app = staff_app.group(
    "history",
    "A staffer's history: `list` reads it, `add` records a session it had before, given up some other way than rotate.",
)


@history_app.command("list")
def history_list(ctx: typer.Context, staffer: Annotated[str | None, STAFFER.argument] = None) -> Shown:
    """A staffer's history, oldest first: the sessions it had before, with when and why each was rotated, and its hires, dismissals, renames and descriptions on this machine (anyone)."""
    sid = STAFFER.get(staffer)
    entries = StaffHistoryList(sid).perform()
    return listing.Listing[dict[str, Any]](
        [
            listing.Column("at", lambda r: listing.dim(r["at"])),
            listing.Column("event", lambda r: Text(r["event"], style="cyan")),
            listing.Column("session", lambda r: listing.short_id(r["session"])),
            listing.Column("detail", lambda r: r["detail"] or "-", wrap=True),
        ],
        lambda r: dict(r),
        empty="no history here",
    ).of(entries)


@history_app.command("add")
def history_add(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
    session: Annotated[str | None, typer.Argument(help="The full ID of the session it had before.")] = None,
    at: Annotated[
        str | None, typer.Option("--at", help="When it was given up, as an ISO time with its UTC offset; default now.")
    ] = None,
    reason: Annotated[str | None, typer.Option("--reason", help="Why; asked for at a terminal if not given.")] = None,
) -> Changes:
    """Record a session a staffer had before, as rotate does (who may describe it, and the staffer itself)."""
    st = Staffer.find(STAFFER.get(staffer))
    old = OLD_SESSION.get(session)
    changes = Changes()
    changes.one(st.staff_file.name, StaffHistoryAdd(st, session_id=old, at=at, reason=REASON.get(reason)))
    return changes


NO_SCOPE = "none"  # how the command line says a staffer has no scope
SCOPE = select.OneOf(
    {Scope.DEVICE: "the machine's top manager", Scope.FOLDER: "a manager of its folder", NO_SCOPE: "a specialist"},
    "a scope",
    "Which scope?",
)


@staff_app.command()
def scope(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
    value: Annotated[
        str | None,
        typer.Argument(
            help="device, folder or none; picked at a terminal, and left out off one, the scope it has.",
            show_default=False,
        ),
    ] = None,
) -> Changes | Shown:
    """Give a staffer device or folder scope, or `none` to clear it (the user's; folder scope, on its own machine,
    a device scope's where the user allows it). With no scope given off a terminal, show the one it has."""
    c: Context = ctx.obj
    sid = STAFFER.get(staffer)
    now = ShowStaffScope(sid).perform() or NO_SCOPE
    if value is None and not prompt.interactive():
        name = c.name_of(sid) or sid
        return Shown({"staffer": name, "session": sid, "scope": now}, [Text(f"{name}: {now}")])
    chosen = value if value is not None else SCOPE.where(message="Which scope?", current=now).get()
    chosen = SCOPE.resolve(chosen)
    changes = Changes()
    changes.one(c.name_of(sid) or sid, StaffScope(sid, scope=None if chosen == NO_SCOPE else Scope(chosen)))
    return changes


ON_OFF = select.OneOf({"on": "its login unit starts it", "off": "it is started by hand"}, "on or off", "Autostart?")


@staff_app.command()
def autostart(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
    value: Annotated[
        str | None,
        typer.Argument(help="on or off; picked at a terminal, and left out off one, what it is.", show_default=False),
    ] = None,
    machine: Annotated[
        str | None, typer.Option("--machine", help="The machine, as trust.yaml names it; default: this one.")
    ] = None,
) -> Changes | Shown:
    """Whether a machine's login unit starts a staffer (the user's; on its own machine, a device scope's where the
    user allows it). With no value given off a terminal, show whether it does; with no staffer at a terminal, tick
    the staffers that start at login."""
    c: Context = ctx.obj
    host = machine or c.machine.hostname
    if staffer is None and value is None and prompt.interactive():
        now_on = set(c.trust.autostart(host))
        ticked = set(
            STAFFER.where(
                on=host, many=True, checked=frozenset(now_on), none=True, message=f"Which start at login on {host}?"
            ).get()
        )
        changes = Changes()
        if not (changed := sorted(ticked ^ now_on, key=lambda s: c.name_of(s) or s)):
            changes.say(Text("nothing to change"))
            return changes
        return changes.each(
            [(c.name_of(s) or s, lambda s=s: StaffAutostart(s, add=s in ticked, host=machine)) for s in changed],
            "Change whether {} start at login?",
            "changed",
        )
    sid = STAFFER.where(on=host).get(staffer)
    now = "on" if ShowStaffAutostart(sid, host=machine).perform() else "off"
    if value is None and not prompt.interactive():
        name = c.name_of(sid) or sid
        return Shown({"staffer": name, "session": sid, "machine": host, "autostart": now}, [Text(f"{name}: {now}")])
    chosen = ON_OFF.resolve(value) if value is not None else ON_OFF.where(message="Autostart?", current=now).get()
    changes = Changes()
    changes.one(c.name_of(sid) or sid, StaffAutostart(sid, add=chosen == "on", host=machine))
    return changes
