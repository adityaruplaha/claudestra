"""`claudestra permissions list`: who may take each action, which anyone may list, and the user's changes to it, kept
in trust.yaml's `permissions` as what differs from the defaults (docs/design.md §4)."""

from __future__ import annotations

import shlex
from typing import Annotated

import typer
from rich.text import Text

from ..actions.permissions import Kinds, Relations, Rule, ToFolder, grantable_slugs, matrix, sub_rules
from ..actions.permissions_change import ChangePermissions
from ..actions.permissions_list import Permissions
from ..context import Context
from ..schema import CASE
from ..vocabulary import Kind, Relation
from . import listing, prompt, select
from .base import permissions_app
from .output import Changes, Shown


@permissions_app.command("list")
def list_() -> Shown:
    """Who may take each action: on a session, by the caller's relation to it; otherwise, by the caller's kind.
    As the rules stand, with what trust.yaml changed from the defaults marked *. A case of a command with a rule
    of its own is listed under it."""
    relations, rules, subs = Permissions().perform()

    def case(name: str) -> dict:
        """What says a rule is one case of a command: the command, the case's name under it, and the case."""
        if (sub := subs.get(name)) is None:
            return {}
        return {"parent": sub.parent, "key": sub.key, "label": sub.label}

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
        "actions": {v: rule(v, r) | case(v) for v, r in rules.items()},
    }
    names = {Kind.HUMAN: "the user", Kind.DEVICE: "device scope"}

    def cell(relation: Relation) -> listing.Column:
        def of(row) -> listing.Cell:
            verb, r = row
            if not isinstance(r, Relations):
                return ""
            now, changed = r.effective(verb), (relation in r.effective(verb)) != (relation in r.allowed)
            if relation in now:
                return Text("yes*" if changed else "yes", style="green")
            return Text("no*", style="red") if changed else Text("-", style="dim")

        return listing.Column(f"{relation.prose}\n({relation.slug})", of, wrap=True, centred=True)

    def otherwise(row) -> str:
        verb, r = row
        if isinstance(r, Relations):
            return "to the folder it will work in" if isinstance(r, ToFolder) else ""
        if isinstance(r, Kinds):
            now = r.effective(verb)
            return (" or ".join(names.get(k, k) for k in sorted(now)) or "no one") + ("*" if now != r.kinds else "")
        return r.note

    def named(row) -> Text:
        """A command by its words; a case of it under it, by the name that follows the command's and what it is."""
        name, _ = row
        if (sub := subs.get(name)) is None:
            return Text(name, style="bold")
        return Text.assemble("  ", (f"{CASE}{sub.key}", "bold"), (f"  {sub.label}", "dim"))

    table = listing.Listing(
        [
            listing.Column("action", named, wrap=True),
            *(cell(r) for r in relations),
            listing.Column("otherwise, by kind", otherwise, wrap=True),
        ],
        lambda row: rule(*row) | case(row[0]),
    ).table(rules.items())
    text: list = [table]
    if subs:
        example = next(iter(subs.values()))
        text.append(
            Text(
                f"A row under a command is one case of it with a rule of its own, named after it: {example.name!r}",
                style="dim",
            )
        )
    if Context.current().trust.permissions:
        text.append(
            Text("* changed from the default in trust.yaml; `claudestra permissions reset` undoes it", style="dim")
        )
    return Shown(record, text)


ActionArg = Annotated[
    str | None,
    typer.Argument(
        help="The action, as `permissions list` names it: a command, or a case of one as the command, a colon and "
        "the case ('staff rotate:named-in-trust'); picked at a terminal.",
        show_default=False,
    ),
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


def _switches(rules: dict[str, Rule]) -> tuple[list[prompt.SwitchColumn], list[prompt.SwitchRow]]:
    """The rules as a table of switches: a row for each, a sub-rule under its command; a column for each relation,
    by its slug, then one for each kind a rule on anything else may hold, the user's shared with the relation.
    A switch may change where the config may add what it is to the rule, or take it away."""
    subs = sub_rules()
    relations = Relation.named()
    by_kind = [r for r in rules.values() if isinstance(r, Kinds)]
    kinds = [k for k in Kind if k is not Kind.HUMAN and any(k in r.kinds | r.grantable for r in by_kind)]
    # A relation a rule can be written in is named by its value.
    columns = [prompt.SwitchColumn(r.value, r.value.replace("-over-", "\nover\n"), r.meaning) for r in relations]
    columns += [prompt.SwitchColumn(f"{KIND}{k.slug}", f"any\n{k.slug}", k.meaning) for k in kinds]

    def row(name: str, rule: Rule) -> prompt.SwitchRow:
        may_add, may_take = grantable_slugs(rule)
        held: dict[str, tuple[str, bool, bool]] = {}  # by column: the slug, whether it is allowed, and by default
        if isinstance(rule, Relations):
            now = rule.effective(name)
            held = {r.value: (r.value, r in now, r in rule.allowed) for r in relations}
        elif isinstance(rule, Kinds):
            now = rule.effective(name)
            held = {
                (Relation.USER.value if k is Kind.HUMAN else f"{KIND}{k.slug}"): (k.slug, k in now, k in rule.kinds)
                for k in [Kind.HUMAN, *kinds]
            }
        switches = {
            column: prompt.Switch(on, default, fixed=slug not in (may_take if default else may_add))
            for column, (slug, on, default) in held.items()
        }
        sub = subs.get(name)
        label = Text.assemble("  ", (f"{CASE}{sub.key}", "bold")) if sub else Text(name, style="bold")
        return prompt.SwitchRow(name, label, f"{sub.parent}, {sub.label}" if sub else name, switches)

    return columns, [row(name, rule) for name, rule in rules.items()]


KIND = "kind:"  # before a kind's slug, in the key of its column


@permissions_app.command()
def edit() -> Changes:
    """Change who may take each action in a table of every rule, at a terminal: each change is one that
    `permissions allow`, `deny` or `reset` makes, and they are made together once the table is applied."""
    ChangePermissions(mode="reset").authorize()
    rules = matrix()
    columns, rows = _switches(rules)
    switched = prompt.switches(
        "Who may take each action?",
        columns,
        rows,
        "change who may take an action with `claudestra permissions allow`, `deny` and `reset`",
    )
    defaults = {(row.key, column): switch.default for row in rows for column, switch in row.switches.items()}
    actions = []
    for (name, column), on in switched.items():
        mode = "reset" if on == defaults[name, column] else ("allow" if on else "deny")
        who = column.removeprefix(KIND)
        actions.append(
            (
                f"permissions {mode} {shlex.quote(name)} {who}",
                lambda mode=mode, name=name, who=who: ChangePermissions(mode=mode, key=name, who=who),
            )
        )
    changes = Changes()
    if not actions:
        changes.say(Text("nothing to change: the table was left as it was", style="yellow"))
    return changes.each(actions, "Go ahead with {}?", "changed")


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
