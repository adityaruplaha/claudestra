"""docs/design.md's permission tables (§4) say what the actions declare: a change to who may do what is
a change to both, or this fails."""

from __future__ import annotations

from pathlib import Path

from claudestra.actions import permissions as perm
from claudestra.vocabulary import Relation

DESIGN = Path(__file__).resolve().parents[1] / "docs/design.md"
COLUMNS = {
    "User": Relation.USER,
    "Manager": Relation.MANAGER,
    "D: manager": Relation.D_MANAGER,
    "D: unmanaged": Relation.D_UNMANAGED,
    "D: managed": Relation.D_MANAGED,
    "D: device": Relation.D_DEVICE,
    "D: visitor": Relation.D_VISITOR,
    "D: off staff": Relation.D_OTHER,
    "Login": Relation.LOGIN_AUTOSTART,
}
KINDS = {"the user": {"human"}, "the user, or a device scope": {"human", "device"}}


def _table(after: str) -> list[list[str]]:
    """The rows of the first table after the line `after`, header and rule dropped."""
    lines = DESIGN.read_text().splitlines()
    rows, start = [], lines.index(after) + 1
    for line in lines[start:]:
        if line.startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif rows:
            break
    return rows


def test_the_tables_match_what_each_action_declares():
    rules = perm.matrix()
    on_session = _table("**Actions on a session:**")
    header, body = on_session[0][1:], on_session[2:]
    written = {}
    for row in body:
        allowed = {COLUMNS[h] for h, cell in zip(header, row[1:], strict=True) if cell in ("✅", "⚠️")}
        if row[0] in ("fix-name", "staff describe", "staff history add") or row[0].startswith("open-items "):
            allowed.add(Relation.SELF)  # "also allow the staffer itself"
        written[row[0]] = allowed
    for row in _table("**Actions on anything else:**")[2:]:
        for verb in row[0].split(", "):
            written[verb] = KINDS[row[1]]
    declared = {
        v: set(getattr(r, "allowed", None) or getattr(r, "kinds", set()))
        for v, r in rules.items()
        if not isinstance(r, perm.Anyone)
    }
    assert written == declared


def test_the_delegations_match_what_each_rule_may_be_given():
    """The table of what the config may add to a rule otherwise the user's alone matches the code, and every
    other rule otherwise the user's alone can be given nothing."""
    rules = perm.matrix()
    kinds = {"a device scope": {"device"}, "a device scope (adding only)": {"device"}}
    written = {}
    for row in _table(
        "- **Adding, to an action that is otherwise the user's alone:** only these, each of them by a device scope, for its own machine and the staffers on it:"
    )[2:]:
        cell = row[1].replace(" (folder scope only)", "")
        written[row[0]] = kinds.get(cell) or {COLUMNS[c.strip()] for c in cell.split(",")}
    for verb, r in rules.items():
        default = getattr(r, "allowed", None) or getattr(r, "kinds", None) or set()
        if default <= {Relation.USER, "human"} and not isinstance(r, perm.Anyone):
            assert set(r.grantable) == written.get(verb, set()), verb
