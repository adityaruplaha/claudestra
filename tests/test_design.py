"""docs/design.md's permission tables (§4) say what the actions declare: a change to who may do what is
a change to both, or this fails."""

from __future__ import annotations

import ast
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


# --- where the libraries with a seam may be imported ---------------------------------------------------

SRC = Path(__file__).resolve().parents[1] / "src" / "claudestra"


def _imports(file: Path) -> list[tuple[str, bool]]:
    """Every module a file imports, by its full name as written, and whether inside a function."""
    tree = ast.parse(file.read_text())
    inside = {
        id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) for n in ast.walk(f)
    }
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(a.name, id(node) in inside) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            found += [(f"{'.' * node.level}{node.module or ''}", id(node) in inside)]
    return found


def test_the_prompt_libraries_are_imported_by_the_prompt_module_alone():
    """A question is asked through cli/prompt, so the library that draws it can change in one place."""
    libraries = ("questionary", "prompt_toolkit", "textual", "rich.prompt")
    for file in SRC.rglob("*.py"):
        if SRC / "cli" / "prompt" in file.parents:
            continue
        used = [name for name, _ in _imports(file) if name.startswith(libraries)]
        assert not used, f"{file.relative_to(SRC)} imports {used}"


def test_typers_private_parts_are_imported_in_one_module():
    for file in SRC.rglob("*.py"):
        if file.name == "typer_internals.py":
            continue
        used = [name for name, _ in _imports(file) if name.startswith("typer._")]
        assert not used and "typer._" not in file.read_text(), f"{file.relative_to(SRC)} uses typer's private parts"


def test_the_command_line_is_read_in_one_place_and_imports_at_the_top():
    """`sys.argv` is read where a run begins; and the only import inside a function under cli/ is the one that
    keeps Textual from being loaded by a command that shows no list."""
    reads = [f.relative_to(SRC).as_posix() for f in (SRC / "cli").rglob("*.py") if "sys.argv" in f.read_text()]
    assert reads == ["cli/base.py"] and (SRC / "cli" / "base.py").read_text().count("sys.argv") == 1
    late = {
        (file.relative_to(SRC).as_posix(), name)
        for file in (SRC / "cli").rglob("*.py")
        for name, in_function in _imports(file)
        if in_function
    }
    assert late == {("cli/prompt/__init__.py", ".")}
