"""`claudestra preferences`: the user's preferences, which sessions follow. Listing them is anyone's; setting one
is the user's alone."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.text import Text

from ..actions.preferences_list import ShowPreferences
from ..actions.preferences_set import SetPreference
from ..ops import preferences as prefs
from . import select
from .base import preferences_app, refusing
from .output import Changes, Shown

KEY = select.OneOf(
    {k: p.question for k, p in prefs.PREFERENCES.items()},
    "a preference",
    "Which preference?",
    help=f"One of {', '.join(prefs.PREFERENCES)}; picked at a terminal.",
)


def value_of(key: str, token: str | None = None):
    """A preference's value: given, or at a terminal picked from its choices or typed; as its preference takes it."""
    pref = prefs.PREFERENCES[key]
    if isinstance(pref, prefs.Choice):
        return select.OneOf(pref.choices, "a value", pref.question).get(token)
    default = str(pref.default) if isinstance(pref, prefs.Number) else ""
    return refusing(
        lambda: prefs.parse(key, select.Text(f"{pref.question} ({pref.takes})", "a value", default).get(token))
    )


@preferences_app.command("list")
def list_() -> Shown:
    """Every preference, its value, and what that means; one not chosen says what holds until it is."""
    shown = refusing(ShowPreferences().perform)
    means = {k: prefs.PREFERENCES[k].means(v) for k, v in shown.items()}
    return Shown(
        {k: {"value": v, "means": means[k]} for k, v in shown.items()},
        [
            Text.assemble(
                (f"{k}: ", "bold"),
                ("-" if v is None else str(v), ""),
                ("" if means[k] == v else f"  ({means[k]})", "dim"),  # free text means itself
            )
            for k, v in shown.items()
        ],
    )


@preferences_app.command("set")
def set_(
    key: KEY.arg = None,
    value: Annotated[
        str | None,
        typer.Argument(
            help="One of its choices, or a number or text; picked or typed at a terminal.", show_default=False
        ),
    ] = None,
) -> Changes:
    """Set one preference: to one of its choices, or for a number or text, to what is typed."""
    key = KEY.get(key)
    chosen = value_of(key, value)
    changes = Changes()
    changes.one(key, SetPreference(key, chosen))
    return changes
