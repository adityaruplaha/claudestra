"""`claudestra config`: trust.yaml and staff.d/ as files: show trust.yaml as claudestra reads it, check both
against this machine, and migrate trust.yaml to the layout this claudestra writes (the user's, at a terminal)."""

from __future__ import annotations

import json

import typer
from rich.text import Text

from ..actions.config_check import ConfigCheck
from ..actions.config_migrate import ConfigMigrate
from ..actions.config_show import ConfigShow
from .base import config_app, refusing
from .ui import (
    AsJson,
    Dry,
    Yes,
    go_ahead,
    out,
)


@config_app.command()
def check(ctx: typer.Context, as_json: AsJson = False) -> None:
    """trust.yaml and staff.d/ against this machine."""
    problems, warnings = refusing(ConfigCheck().perform)
    if as_json:
        print(json.dumps({"errors": problems, "warnings": warnings}, indent=2))
        raise typer.Exit(1 if problems else 0)
    for p in problems:
        out.print(Text("error    ", style="bold red") + Text(p))
    for w in warnings:
        out.print(Text("warning  ", style="yellow") + Text(w))
    if not problems and not warnings:
        out.print(Text("no problems", style="green"))
    raise typer.Exit(1 if problems else 0)


@config_app.command()
def show() -> None:
    """trust.yaml as claudestra reads it, with each session's current name."""
    print(refusing(ConfigShow().perform), end="")


@config_app.command()
def migrate(dry: Dry = False, yes: Yes = False) -> None:
    """Write trust.yaml in this claudestra's layout (the user, at a terminal)."""
    refusing(lambda: ConfigMigrate().perform(go_ahead(yes, dry)))
