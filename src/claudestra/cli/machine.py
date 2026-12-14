"""`claudestra machine`: the machines trust.yaml describes. Listing them is anyone's; adding and removing
one is the user's alone."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..actions.machine import ChangeMachine
from ..actions.machine_list import MachineList
from ..context import Context
from ..trust import MachineConf
from . import listing, select
from .base import machine_app
from .output import Changes, Shown

OTHER_OR_THIS = select.Machines(other=False, help="The machine, as trust.yaml names it; picked at a terminal.")


@machine_app.command("list")
def machine_list(ctx: typer.Context) -> Shown:
    """The machines trust.yaml describes: home, ssh address, and how many staffers start at login."""
    c: Context = ctx.obj
    here = c.machine.hostname
    return listing.Listing[MachineConf](
        [
            listing.Column(
                "machine",
                lambda m: (
                    listing.machine(m.hostname, here)
                    + (Text(" (this one)", style="dim") if m.hostname.lower() == here.lower() else Text(""))
                ),
            ),
            listing.Column("home", lambda m: str(m.home)),
            listing.Column("ssh", lambda m: listing.dim(m.ssh) if not m.ssh else m.ssh),
            listing.Column("autostart", lambda m: str(len(m.autostart))),
        ],
        lambda m: {
            "machine": m.hostname,
            "this_one": m.hostname.lower() == here.lower(),
            "home": str(m.home),
            "ssh": m.ssh,
            "autostart": m.autostart,
        },
    ).of(MachineList().perform())


Host = Annotated[str | None, typer.Argument(help="The machine's hostname; default: this one.", show_default=False)]


@machine_app.command()
def add(
    host: Host = None,
    home: Annotated[Path | None, typer.Option("--home", help="Its home folder (another machine only).")] = None,
    machine_id: Annotated[
        str | None, typer.Option("--machine-id", help="Its derived ID, as `machine add` prints it there.")
    ] = None,
    ssh: Annotated[str | None, typer.Option("--ssh", help="user@address, if it accepts connections.")] = None,
) -> Changes:
    """Describe a machine in trust.yaml. This machine's home and derived ID are worked out here; another's are
    given, as `machine add` run there prints them."""
    changes = Changes()
    changes.one(host or "this machine", ChangeMachine(add=True, host=host, home=home, machine_id=machine_id, ssh=ssh))
    return changes


@machine_app.command()
def remove(host: Host = None) -> Changes:
    """Take a machine out of trust.yaml."""
    name = OTHER_OR_THIS.get(host)
    changes = Changes()
    changes.one(name, ChangeMachine(add=False, host=name))
    return changes
