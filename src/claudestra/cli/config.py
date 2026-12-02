"""`claudestra config`: trust.yaml and staff.d/ as files: show trust.yaml as claudestra reads it, check both
against this machine, and migrate trust.yaml to the layout this claudestra writes (the user's, at a terminal)."""

from __future__ import annotations

import typer
from rich.text import Text

from ..actions.config_check import ConfigCheck
from ..actions.config_migrate import ConfigMigrate
from ..actions.config_show import ConfigShow
from .base import config_app, refusing
from .output import Changes, Shown
from .ui import text_only


@config_app.command()
def check(ctx: typer.Context) -> Shown:
    """trust.yaml and staff.d/ against this machine."""
    problems, warnings = refusing(ConfigCheck().perform)
    text = [Text("error    ", style="bold red") + Text(p) for p in problems]
    text += [Text("warning  ", style="yellow") + Text(w) for w in warnings]
    return Shown(
        {"errors": problems, "warnings": warnings},
        text or [Text("no problems", style="green")],
        1 if problems else 0,
    )


@config_app.command()
@text_only
def show() -> None:
    """trust.yaml as claudestra reads it, with each session's current name."""
    print(refusing(ConfigShow().perform), end="")


@config_app.command()
def migrate() -> Changes:
    """Write trust.yaml in this claudestra's layout (the user, at a terminal)."""
    changes = Changes()
    changes.one("trust.yaml", ConfigMigrate())
    return changes
