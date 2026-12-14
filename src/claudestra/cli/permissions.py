"""`claudestra permissions list`: who may take each action, which anyone may list, and the user's changes to it, kept
in trust.yaml's `permissions` as what differs from the defaults (docs/design.md §4)."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from ..actions.permissions import Kinds, Relations, ToFolder, grantable_slugs, matrix
from ..actions.permissions_change import ChangePermissions
from ..actions.permissions_list import Permissions
from ..vocabulary import Kind
from . import select
from .base import permissions_app
from .output import Changes, Shown


@permissions_app.command("list")
def list_() -> Shown:
    """Who may take each action: on a session, by the caller's relation to it; otherwise, by the caller's kind.
    As the rules stand, with what trust.yaml changed from the defaults marked *."""
    relations, rules = Permissions().perform()

    def rule(verb, r) -> dict:
        if isinstance(r, Relations):
            return {
                "relations": sorted(x.prose for x in r.effective(verb)),
                "default": sorted(x.prose for x in r.allowed),
                "grantable": sorted(x.prose for x in r.grantable),
                "to_folder": isinstance(r, ToFolder),
            }
        if isinstance(r, Kinds):
            return {
                "kinds": sorted(r.effective(verb)),
                "default": sorted(r.kinds),
                "grantable": sorted(r.grantable),
            }
        return {"anyone": r.note}

    record = {
        "relations": [r.prose for r in relations],
        "names": {r.prose: r.slug for r in relations},
        "actions": {v: rule(v, r) for v, r in rules.items()},
    }
    t = Table(box=None, header_style="bold", pad_edge=False)
    t.add_column("action", style="bold", no_wrap=True)
    for r in relations:
        t.add_column(f"{r.prose}\n({r.slug})", justify="center")
    t.add_column("otherwise, by kind")
    names = {Kind.HUMAN: "the user", Kind.DEVICE: "device scope"}
    for verb, rule in rules.items():
        if isinstance(rule, Relations):
            now = rule.effective(verb)

            def cell(r, now=now, rule=rule):
                changed = (r in now) != (r in rule.allowed)
                if r in now:
                    return Text("yes*" if changed else "yes", style="green")
                return Text("no*", style="red") if changed else Text("-", style="dim")

            t.add_row(
                verb,
                *(cell(r) for r in relations),
                "to the folder it will work in" if isinstance(rule, ToFolder) else "",
            )
        elif isinstance(rule, Kinds):
            now = rule.effective(verb)
            kinds = " or ".join(names.get(k, k) for k in sorted(now)) or "no one"
            t.add_row(verb, *("" for _ in relations), kinds + ("*" if now != rule.kinds else ""))
        else:
            t.add_row(verb, *("" for _ in relations), rule.note)
    from ..context import Context

    text: list = [t]
    if Context.current().trust.permissions:
        text.append(
            Text("* changed from the default in trust.yaml; `claudestra permissions reset` undoes it", style="dim")
        )
    return Shown(record, text)


ActionArg = Annotated[
    str | None,
    typer.Argument(help="The action, as `permissions list` names it; picked at a terminal.", show_default=False),
]
WhoArg = Annotated[
    str | None,
    typer.Argument(
        help="A relation (user, manager, device-over-manager, …) or, for an action on anything else, a kind; "
        "picked at a terminal.",
        show_default=False,
    ),
]


def _change(mode: str, action: str | None, who: str | None) -> Changes:
    """At a terminal, what is left out is picked: an action whose rule may change, then a relation or kind the
    change may name. What is given goes to the action as it is, which says why it cannot be."""
    rules = matrix()
    if action is None:
        changeable = {v: "" for v, r in rules.items() if any(grantable_slugs(r))}
        action = select.OneOf(changeable, "an action", f"{mode.capitalize()} which action?").get()
    if who is None and action in rules:
        may_add, may_take = grantable_slugs(rules[action])
        offered = may_add if mode == "allow" else may_take
        who = select.OneOf(
            {s: "" for s in sorted(offered)}, "a relation or kind", f"{mode.capitalize()} it to whom?"
        ).get()
    changes = Changes()
    changes.one(
        " ".join(x for x in (action, who) if x) or "every action", ChangePermissions(mode=mode, key=action, who=who)
    )
    return changes


@permissions_app.command()
def allow(action: ActionArg = None, who: WhoArg = None) -> Changes:
    """Allow an action to a relation or kind its default does not, or take back a deny."""
    return _change("allow", action, who)


@permissions_app.command()
def deny(action: ActionArg = None, who: WhoArg = None) -> Changes:
    """Deny an action to a relation or kind its default allows, or take back an allow."""
    return _change("deny", action, who)


@permissions_app.command()
def reset(
    action: Annotated[str | None, typer.Argument(help="The action; none resets every one.")] = None,
    who: Annotated[str | None, typer.Argument(help="The relation or kind; none resets the whole action.")] = None,
) -> Changes:
    """Put permissions back to their defaults: one relation's on an action, one action's, or all of them."""
    changes = Changes()
    changes.one(
        " ".join(x for x in (action, who) if x) or "every action", ChangePermissions(mode="reset", key=action, who=who)
    )
    return changes
