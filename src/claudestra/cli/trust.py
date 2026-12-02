"""`claudestra trust …`: trust.yaml, changed by command rather than by hand. Every change is the user's, and
refused in restricted mode, but for those the user delegates to a device scope in trust.yaml's `permissions`
(docs/design.md §4), which `trust permissions` changes; `trust show` is for anyone."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from ..actions.trust_autostart import TrustAutostart
from ..actions.trust_grant import TrustGrant
from ..actions.trust_machine import TrustMachine
from ..actions.trust_migrate import TrustMigrate
from ..actions.trust_permissions import TrustPermissions
from ..actions.trust_revoke import TrustRevoke
from ..actions.trust_show import TrustShow
from ..actions.trust_tag import TrustTag
from ..context import Context
from ..trust import SCOPES, TAGS, tilde
from . import listing, select
from .base import app, refusing
from .ui import AsJson, Dry, Yes, go_ahead

trust_app = typer.Typer(
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="trust.yaml: scopes, autostart, tags, machines and permissions (the user's alone to change).",
)
app.add_typer(trust_app, name="trust")

STAFFER = select.Staffers()
SCOPED = select.Staffers(scoped=True, help="A staffer with a scope; picked at a terminal.")
SCOPE = select.OneOf({s: "" for s in SCOPES}, "a scope", "Which scope?")
CHANGE = select.OneOf({"add": "", "remove": ""}, "add or remove", "Add or remove?")
FOLDER = select.Folder(help="The folder; browsed to at a terminal.")
SESSION = select.Sessions()
TAGGED = select.Tagged()
TARGET = select.OneOf(
    {"folder": "every session under a folder", "session": "one session"},
    "folder or session",
    "Tag a folder or a session?",
)
Session = STAFFER.arg
Machine = Annotated[
    str | None, typer.Option("--machine", help="The machine, as trust.yaml names it; default: this one.")
]


class Change(StrEnum):
    add = "add"
    remove = "remove"


ChangeArg = Annotated[Change | None, typer.Argument(help="add or remove; picked at a terminal.", show_default=False)]


def _change(change: Change | None) -> bool:
    """Whether it adds: as given, or picked at a terminal."""
    return CHANGE.get(change.value if change else None) == "add"


def _do(action, yes: bool, dry: bool) -> None:
    refusing(lambda: action.perform(go_ahead(yes, dry)))


@trust_app.command("show")
def show(ctx: typer.Context) -> None:
    """trust.yaml as claudestra reads it, with each session's current name."""
    print(refusing(TrustShow().perform), end="")


@trust_app.command("grant")
def grant(
    session: Session = None,
    scope: Annotated[
        str | None, typer.Argument(help="device or folder; picked at a terminal.", show_default=False)
    ] = None,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Give a session a scope."""
    sid = STAFFER.get(session)
    scope = SCOPE.get(scope)
    _do(TrustGrant(sid, scope), yes, dry)


@trust_app.command("revoke")
def revoke(session: Session = None, dry: Dry = False, yes: Yes = False) -> None:
    """Take a session's scope away."""
    _do(TrustRevoke(SCOPED.get(session)), yes, dry)


@trust_app.command("autostart")
def autostart(
    change: ChangeArg = None, session: Session = None, machine: Machine = None, dry: Dry = False, yes: Yes = False
) -> None:
    """Add a staffer to a machine's login list, or remove it."""
    add = _change(change)
    host = machine or Context.current().machine.hostname
    listed = set(Context.current().trust.autostart(host))  # add offers those not yet listed, remove those listed
    pick = STAFFER.where(on=host, keep=lambda sid: (sid in listed) != add)
    _do(TrustAutostart(pick.get(session), add, machine), yes, dry)


tag_app = typer.Typer(
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="Tags on folders and sessions, which limit what may be done to the sessions they cover.",
)
trust_app.add_typer(tag_app, name="tag")
TagsArg = Annotated[
    list[str] | None, typer.Argument(help=f"Tags: {', '.join(TAGS)}; picked at a terminal.", show_default=False)
]
FolderOpt = Annotated[
    Path | None,
    typer.Option("--folder", help="A folder; on another machine (--machine), as a path there.", file_okay=False),
]
SessionOpt = Annotated[str | None, typer.Option("--session", help="A session.", autocompletion=SESSION.complete)]


def _tags(given: list[str] | None, offered: dict[str, str]) -> list[str]:
    """The tags given, or ticked at a terminal from those offered."""
    return select.OneOf(offered, "a tag", "Which tags?", many=True).get(given)


def _target(folder: Path | None, session: str | None, machine: str | None) -> Path | str:
    """The folder or session given, or, at a terminal, which one picked."""
    if folder is not None and session is not None:
        raise typer.BadParameter("give --folder or --session, not both")
    kind = "folder" if folder is not None else "session" if session is not None else TARGET.get()
    if kind == "session":
        return SESSION.get(session).id
    if machine is None:
        return FOLDER.get(folder)
    return folder or Path(select.Text(f"The folder on {machine}:", "the folder").get())


@tag_app.command("add")
def tag_add(
    tags: TagsArg = None,
    folder: FolderOpt = None,
    session: SessionOpt = None,
    machine: Machine = None,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Tag a folder, for every session under it, or one session."""
    target = _target(folder, session, machine)
    _do(TrustTag(target, True, _tags(tags, TAGS), machine), yes, dry)


@tag_app.command("remove")
def tag_remove(
    tags: TagsArg = None,
    folder: FolderOpt = None,
    session: SessionOpt = None,
    machine: Machine = None,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Take tags off a folder or a session, picked at a terminal from what is tagged."""
    if folder is None and session is None:
        target = TAGGED.where(host=machine).get()
    else:
        target = _target(folder, session, machine)
    t = Context.current().trust
    if isinstance(target, str):
        now = t.session_tags.get(target, frozenset())
    else:
        mc = t.machines.get((machine or Context.current().machine.hostname).lower())
        written = tilde(target, mc.home) if mc else str(target)
        now = next((g for f, g in t.protected_raw.get(mc.hostname if mc else "", []) if f == written), frozenset())
    _do(TrustTag(target, False, _tags(tags, {k: v for k, v in TAGS.items() if k in now}), machine), yes, dry)


@tag_app.command("list")
def tag_list(as_json: AsJson = False) -> None:
    """Every tagged folder, on every machine, and every tagged session."""
    c = Context.current()
    rows = [("folder", f, h, tags) for h, entries in c.trust.protected_raw.items() for f, tags in entries]
    rows += [("session", sid, c.name_of(sid) or "-", tags) for sid, tags in c.trust.session_tags.items()]
    listing.Listing(
        [
            listing.Column("folder or session", lambda r: listing.name(r[1])),
            listing.Column("machine or name", lambda r: r[2]),
            listing.Column("tags", lambda r: " ".join(sorted(r[3])), style="yellow"),
        ],
        lambda r: {"kind": r[0], r[0]: r[1], "machine" if r[0] == "folder" else "name": r[2], "tags": sorted(r[3])},
        empty="nothing is tagged",
    ).print(rows, as_json)


@trust_app.command("migrate")
def migrate(dry: Dry = False, yes: Yes = False) -> None:
    """Write trust.yaml in this claudestra's layout (the user, at a terminal)."""
    _do(TrustMigrate(), yes, dry)


@trust_app.command("machine")
def machine(
    change: ChangeArg = None,
    host: Annotated[str | None, typer.Argument(help="The machine's hostname; default: this one.")] = None,
    home: Annotated[Path | None, typer.Option("--home", help="Its home folder (another machine only).")] = None,
    machine_id: Annotated[
        str | None, typer.Option("--machine-id", help="Its derived ID, as `trust machine add` prints it there.")
    ] = None,
    ssh: Annotated[str | None, typer.Option("--ssh", help="user@address, if it accepts connections.")] = None,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Describe a machine in trust.yaml, or remove it. This machine's home and ID are worked out here."""
    _do(TrustMachine(_change(change), host, home, machine_id, ssh), yes, dry)


permissions_app = typer.Typer(
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="Who may do what, where it differs from the defaults (`claudestra permissions` shows the rules).",
)
trust_app.add_typer(permissions_app, name="permissions")
ActionArg = Annotated[
    str, typer.Argument(help="The action, as `claudestra permissions` names it (quote one with spaces).")
]
WhoArg = Annotated[
    str,
    typer.Argument(
        help="A relation (user, manager, device-over-manager, …) or, for an action on anything else, a kind."
    ),
]


@permissions_app.command("allow")
def permissions_allow(action: ActionArg, who: WhoArg, dry: Dry = False, yes: Yes = False) -> None:
    """Allow an action to a relation or kind its default does not, or take back a deny."""
    _do(TrustPermissions("allow", action, who), yes, dry)


@permissions_app.command("deny")
def permissions_deny(action: ActionArg, who: WhoArg, dry: Dry = False, yes: Yes = False) -> None:
    """Deny an action to a relation or kind its default allows, or take back an allow."""
    _do(TrustPermissions("deny", action, who), yes, dry)


@permissions_app.command("reset")
def permissions_reset(
    action: Annotated[str | None, typer.Argument(help="The action; none resets every one.")] = None,
    who: Annotated[str | None, typer.Argument(help="The relation or kind; none resets the whole action.")] = None,
    dry: Dry = False,
    yes: Yes = False,
) -> None:
    """Put permissions back to their defaults: one relation's on an action, one action's, or all of them."""
    _do(TrustPermissions("reset", action, who), yes, dry)
