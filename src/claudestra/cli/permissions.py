"""`claudestra permissions list`: who may take each action, which anyone may list, and the user's changes to it, kept
in trust.yaml's `permissions` as what differs from the defaults (docs/design.md §4)."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.text import Text

from ..actions.permissions import Anyone, Kinds, Relations, Rule, ToFolder, cases, cases_of, grantable_slugs, matrix
from ..actions.permissions_change import ChangePermissions
from ..actions.permissions_list import Permissions
from ..context import Context
from ..vocabulary import Kind, Relation, RuleName
from . import listing, prompt, select
from .base import permissions_app
from .output import Changes, Shown


@permissions_app.command("list")
def list_() -> Shown:
    """Who may take each action: on a session, by the caller's relation to it; otherwise, by the caller's kind.
    As the rules stand, with what trust.yaml changed from the defaults marked *. A case of a command with a rule
    of its own is listed under it."""
    relations, rules, cases = Permissions().perform()

    def case(name: RuleName) -> dict:
        """What says a rule is one case of a command: the command, the case, and what it covers."""
        if (c := cases.get(name)) is None:
            return {}
        return {"command": c.command, "case": c.case, "about": c.about}

    def rule(name: RuleName, r: Rule) -> dict:
        if isinstance(r, Relations):
            return {
                "relations": sorted(x.prose for x in r.effective(name)),
                "default": sorted(x.prose for x in r.allowed),
                "grantable": sorted(x.prose for x in r.grantable),
                "to_folder": isinstance(r, ToFolder),
            }
        if isinstance(r, Kinds):
            return {
                "kinds": sorted(r.effective(name)),
                "default": sorted(r.kinds),
                "grantable": sorted(r.grantable),
            }
        return {"anyone": r.note} if isinstance(r, Anyone) else {}

    record = {
        "relations": [r.prose for r in relations],
        "names": {r.prose: r.slug for r in relations},
        "actions": {str(name): rule(name, r) | case(name) for name, r in rules.items()},
    }
    names = {Kind.HUMAN: "the user", Kind.DEVICE: "device scope"}

    def cell(relation: Relation) -> listing.Column:
        def of(row: tuple[RuleName, Rule]) -> listing.Cell:
            name, r = row
            if not isinstance(r, Relations):
                return ""
            now, changed = r.effective(name), (relation in r.effective(name)) != (relation in r.allowed)
            if relation in now:
                return Text("yes*" if changed else "yes", style="green")
            return Text("no*", style="red") if changed else Text("-", style="dim")

        return listing.Column(f"{relation.prose}\n({relation.slug})", of, wrap=True, centred=True)

    def otherwise(row: tuple[RuleName, Rule]) -> str:
        name, r = row
        if isinstance(r, Relations):
            return "to the folder it will work in" if isinstance(r, ToFolder) else ""
        if isinstance(r, Kinds):
            now = r.effective(name)
            return (" or ".join(names.get(k, k) for k in sorted(now)) or "no one") + ("*" if now != r.kinds else "")
        return r.note if isinstance(r, Anyone) else ""

    table = listing.Listing(
        [
            listing.Column("action", lambda row: listing.rule(row[0], cases.get(row[0])), wrap=True),
            *(cell(r) for r in relations),
            listing.Column("otherwise, by kind", otherwise, wrap=True),
        ],
        lambda row: rule(*row) | case(row[0]),
    ).table(rules.items())
    text: list = [table]
    if cases:
        example = next(iter(cases.values()))
        text.append(
            Text(
                "A row under a command is a case of it with a rule of its own, which `permissions allow`, `deny` and "
                f"`reset` name with --case: {example.command!r} --case {str(example.case)!r}",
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
    typer.Argument(help="The action, as its command is typed; picked at a terminal.", show_default=False),
]
CaseOption = Annotated[
    str | None,
    typer.Option(
        "--case",
        help="A case of the command with a rule of its own, as `permissions list` names it under the command; "
        "picked at a terminal where the command has cases.",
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


def _rule(action: str | None, case: str | None, rules: select.Rules) -> RuleName:
    """The rule named: a command, and a case of it where one is given. At a terminal what is left out is picked:
    the command among `rules`, then where it has cases, the command's own rule or one of them."""
    if action is None:
        return rules.get()
    if case is None and cases_of(action) and prompt.interactive():
        return rules.where(command=action, message=f"Which rule of {action}?").get()
    return RuleName(action, case)


CHANGEABLE = select.Rules(changeable=True)


def _change(mode: str, action: str | None, case: str | None, who: str | None) -> Changes:
    """At a terminal, what is left out is picked: a rule that may change, then a relation or kind the change may
    name. What is given goes to the action as it is, which says why it cannot be."""
    rules = matrix()
    name = _rule(action, case, CHANGEABLE.where(message=f"{mode.capitalize()} which action?"))
    if who is None and name in rules:
        may_add, may_take = grantable_slugs(rules[name])
        offered = may_add if mode == "allow" else may_take
        who = select.OneOf(
            {s: "" for s in sorted(offered)}, "a relation or kind", f"{mode.capitalize()} it to whom?"
        ).get()
    changes = Changes()
    changes.one(" ".join(x for x in (str(name), who) if x), ChangePermissions(mode=mode, name=name, who=who))
    return changes


@permissions_app.command()
def allow(action: ActionArg = None, who: WhoArg = None, case: CaseOption = None) -> Changes:
    """Allow an action to a relation or kind its default does not, or take back a deny."""
    return _change("allow", action, case, who)


@permissions_app.command()
def deny(action: ActionArg = None, who: WhoArg = None, case: CaseOption = None) -> Changes:
    """Deny an action to a relation or kind its default allows, or take back an allow."""
    return _change("deny", action, case, who)


def _switches(rules: dict[RuleName, Rule]) -> tuple[list[prompt.SwitchColumn], list[prompt.SwitchRow]]:
    """The rules as a table of switches: a row for each, a case under its command; a column for each relation, by
    its slug, then one for each kind a rule on anything else may hold, the user's shared with the relation. A switch
    may change where the config may add what it is to the rule, or take it away; a rule anyone may take is allowed
    in every column, and none of its switches changes."""
    every = cases()
    relations = Relation.named()
    by_kind = [r for r in rules.values() if isinstance(r, Kinds)]
    kinds = [k for k in Kind if k is not Kind.HUMAN and any(k in r.kinds | r.grantable for r in by_kind)]
    # A relation a rule can be written in is named by its value.
    columns = [prompt.SwitchColumn(r.value, r.value.replace("-over-", "\nover\n"), r.meaning) for r in relations]
    columns += [prompt.SwitchColumn(f"{KIND}{k.slug}", f"any\n{k.slug}", k.meaning) for k in kinds]

    def row(name: RuleName, rule: Rule) -> prompt.SwitchRow:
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
        elif isinstance(rule, Anyone):  # allowed to every caller, which nothing in the config changes
            held = {column.key: (column.key, True, True) for column in columns}
        switches = {
            column: prompt.Switch(on, default, fixed=slug not in (may_take if default else may_add))
            for column, (slug, on, default) in held.items()
        }
        case = every.get(name)
        return prompt.SwitchRow(
            str(name), listing.rule_name(name, case), f"{name}: {case.about}" if case else str(name), switches
        )

    return columns, [row(name, rule) for name, rule in rules.items()]


KIND = "kind:"  # before a kind's slug, in the key of its column


@permissions_app.command()
def edit() -> Changes:
    """Change who may take each action in a table of every rule, at a terminal: each change is one that
    `permissions allow`, `deny` or `reset` makes, and they are made together once the table is applied."""
    ChangePermissions(mode="reset").authorize()
    rules = matrix()
    by_key = {str(name): name for name in rules}
    columns, rows = _switches(rules)
    switched = prompt.switches(
        "Who may take each action?",
        columns,
        rows,
        "change who may take an action with `claudestra permissions allow`, `deny` and `reset`",
    )
    defaults = {(row.key, column): switch.default for row in rows for column, switch in row.switches.items()}
    actions = []
    for (key, column), on in switched.items():
        mode = "reset" if on == defaults[key, column] else ("allow" if on else "deny")
        name, who = by_key[key], column.removeprefix(KIND)
        actions.append(
            (
                f"{mode} {who} on {name}",
                lambda mode=mode, name=name, who=who: ChangePermissions(mode=mode, name=name, who=who),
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
    case: CaseOption = None,
) -> Changes:
    """Put permissions back to their defaults: one relation's on an action, one action's, or all of them."""
    name = _rule(action, case, select.Rules()) if action is not None else None
    changes = Changes()
    changes.one(
        " ".join(x for x in (str(name) if name else None, who) if x) or "every action",
        ChangePermissions(mode="reset", name=name, who=who),
    )
    return changes
