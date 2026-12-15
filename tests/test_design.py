"""What the design depends on, held by reading the code (AGENTS.md, docs/architecture.md): docs/design.md's
permission tables (§4) say what the actions declare, every action goes through the one pipeline, and each
mechanism that has one home is used from nowhere else. The layers themselves are import-linter's to hold
(`[tool.importlinter]` in pyproject.toml)."""

from __future__ import annotations

import ast
import enum
import sys
from pathlib import Path

from claudestra import vocabulary
from claudestra.actions import permissions as perm
from claudestra.actions.base import Action
from claudestra.vocabulary import Kind, Relation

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
KINDS = {
    "the user": {"human"},
    "the user, or a device scope": {"human", "device"},
    "the user, or the login unit": {"human", "login"},
}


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
        str(v): set(getattr(r, "allowed", None) or getattr(r, "kinds", set()))
        for v, r in rules.items()
        if not isinstance(r, perm.Anyone)
    }
    assert written == declared


def test_the_delegations_match_what_each_rule_may_be_given():
    """The table of what the config may add to a rule otherwise the user's alone, or the user's and the login
    unit's, matches the code, and every other such rule can be given nothing."""
    rules = perm.matrix()
    kinds = {"a device scope": {"device"}, "a device scope (adding only)": {"device"}}
    written = {}
    for row in _table(
        "- **Adding, to an action that is otherwise the user's alone, or the user's and the login unit's:** only these, each of them by a device scope, for its own machine and the staffers on it:"
    )[2:]:
        cell = row[1].replace(" (folder scope only)", "")
        written[row[0]] = kinds.get(cell) or {COLUMNS[c.strip()] for c in cell.split(",")}
    for verb, r in rules.items():
        default = getattr(r, "allowed", None) or getattr(r, "kinds", None) or set()
        if default <= {Relation.USER, Kind.HUMAN, Kind.LOGIN} and not isinstance(r, perm.Anyone):
            assert set(r.grantable) == written.get(str(verb), set()), verb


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


def test_the_command_line_is_read_in_one_place():
    """`sys.argv` is read where a run begins."""
    reads = [f.relative_to(SRC).as_posix() for f in (SRC / "cli").rglob("*.py") if "sys.argv" in f.read_text()]
    assert reads == ["cli/base.py"] and (SRC / "cli" / "base.py").read_text().count("sys.argv") == 1


# An import inside a function hides an edge of the import graph from whoever reads the top of the file, and is how
# a cycle between two layers is papered over. Each one left, and why it is there.
LATE_IMPORTS = {
    ("cli/prompt/__init__.py", "."): "Textual is loaded by a command only once it has a list or a table to show",
    ("actions/permissions.py", "."): "the rules of every action are read from the actions, which import their rules",
    ("actions/session_stop.py", ".session_compact"): "a stop compacts first, and a compaction may end in a stop",
}


def test_imports_are_at_the_top_of_the_file():
    late = {
        (file.relative_to(SRC).as_posix(), name)
        for file in SRC.rglob("*.py")
        for name, in_function in _imports(file)
        if in_function
    }
    assert late == set(LATE_IMPORTS)


def test_what_is_shipped_to_the_other_machine_imports_the_standard_library_alone():
    """portable.py and remote_helper.py run there as one script, under whatever Python that machine has."""
    for name in ("portable.py", "remote_helper.py"):
        outside = {n.split(".")[0] for n, _ in _imports(SRC / name)} - sys.stdlib_module_names - {"", "__future__"}
        assert not outside, f"{name} imports {sorted(outside)}"
    assert [n for n, _ in _imports(SRC / "remote_helper.py") if n.startswith(".")] == [".portable"]


# --- the one pipeline --------------------------------------------------------------------------------------


def test_every_changing_action_declares_who_may_take_it_what_it_needs_its_plan_and_how_it_is_applied():
    """`perform` is the base class's alone (it refuses a class that defines one, as tests/test_pipeline.py shows),
    so what an action says of itself is these four."""
    changing = [cls for cls in perm.ruled() if cls.changes]
    assert changing
    for cls in changing:
        assert "perform" not in vars(cls), cls.__name__
        assert isinstance(cls.who, perm.Relations | perm.Kinds | perm.Anyone), cls.__name__
        assert isinstance(cls.needs, list), cls.__name__
        assert cls.plan is not Action.plan and cls.apply is not Action.apply, cls.__name__


def _calls(tree: ast.AST, name: str) -> bool:
    """Whether the code calls a function of that name, however it reaches it."""
    return any(
        isinstance(n, ast.Call) and name in (getattr(n.func, "id", None), getattr(n.func, "attr", None))
        for n in ast.walk(tree)
    )


def test_the_log_is_written_by_the_pipeline_alone():
    """A change is logged once, by `perform`; an action says what its entry holds (`logged`) and writes nothing."""
    writers = [
        f.relative_to(SRC).as_posix() for f in SRC.rglob("*.py") if _calls(ast.parse(f.read_text()), "write_log")
    ]
    assert writers == ["actions/base.py"]


def test_a_dry_run_is_the_command_lines_affair():
    """Below the command line nothing is told that a run is a dry one: an action plans, and `perform` stops after
    the plan when whoever asked says no."""
    told = [
        f"{file.relative_to(SRC).as_posix()}:{f.name}"
        for file in SRC.rglob("*.py")
        if SRC / "cli" not in file.parents
        for f in ast.walk(ast.parse(file.read_text()))
        if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)
        for a in [*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs]
        if a.arg in ("dry", "dry_run")
    ]
    assert told == []


# --- process-wide facts are the context's --------------------------------------------------------------------

# The environment is read where a fact about the process or the machine is first learned, and carried from there
# by the context. Each module that reads it, and what it reads.
READS_ENVIRONMENT = {
    "paths.py": "where claudestra's own folders are: the XDG variables and CLAUDESTRA_CONFIG, read once into Paths",
    "context.py": "whether the config folder was given by the environment, read once as the context is made",
    "portable.py": "the XDG helper that paths.py and the script on the other machine share",
    "caller.py": "what the process chain cannot say: a session's own variables and systemd's invocation ID",
    "checks.py": "the doctor check that compares the session Claude Code names with the one the chain gives",
    "runners/tmux.py": "the environment a session is started in is this one's, less what belongs to this session",
    "ops/completion.py": "the shell being set up, and where zsh keeps its startup file",
    "ops/updates.py": "git is run in this environment, with prompts turned off",
    "ops/audit.py": "where tmux keeps its sockets on this machine",
}


def test_the_environment_is_read_only_where_a_fact_is_first_learned():
    readers = {
        file.relative_to(SRC).as_posix()
        for file in SRC.rglob("*.py")
        for n in ast.walk(ast.parse(file.read_text()))
        if (isinstance(n, ast.Attribute) and n.attr in ("environ", "getenv") and getattr(n.value, "id", "") == "os")
    }
    assert readers == set(READS_ENVIRONMENT)


# --- closed sets of words ----------------------------------------------------------------------------------

# A word of a vocabulary is compared as its member, so a new one is found by the type checker. Each comparison
# with a bare string that happens to be spelled like a member, and whose word it is instead.
OTHER_WORDS = {
    ("claude_fs.py", "user"): "the type of a transcript record, which is Claude Code's word",
    ("claude_fs.py", "human"): "the origin of a transcript record, which is Claude Code's word",
    ("ops/summary.py", "user"): "the type of a transcript record, which is Claude Code's word",
    ("ops/open_items.py", "none"): "what is typed for an item that waits on nothing",
    ("cli/top.py", "session"): "a word looked for in a line `whoami` prints, to bold it",
}


def test_a_vocabulary_word_is_compared_as_its_member_never_as_a_string():
    words = {
        m.value
        for cls in vars(vocabulary).values()
        if isinstance(cls, type) and issubclass(cls, enum.StrEnum)
        for m in cls
    }
    spelled = set()
    for file in SRC.rglob("*.py"):
        if file.name == "vocabulary.py":
            continue
        for n in ast.walk(ast.parse(file.read_text())):
            if isinstance(n, ast.Compare):
                for side in [n.left, *n.comparators]:
                    for c in side.elts if isinstance(side, ast.Tuple | ast.Set | ast.List) else [side]:
                        if isinstance(c, ast.Constant) and c.value in words:
                            spelled.add((file.relative_to(SRC).as_posix(), c.value))
    assert spelled == set(OTHER_WORDS)


# --- tests act on a world they build -------------------------------------------------------------------------

# A test lays out a home and gives the context its adapters (tests/conftest.py); it does not reach into a module
# to replace a part of it. What is still replaced, by the attribute and what holds it, and why nothing else would do.
REPLACED = {
    ("runner", "STARTUP_WAIT"): "how long a start waits for a stand-in that never registers: a constant, cut short",
    ("compact_ops", "ANSWER_WAIT"): "how long a compaction waits for a hook the test never runs: a constant, cut short",
    ("compact_ops", "PROTOCOL"): "a later version of the channel, which only a later claudestra would speak",
    ("config", "TRUST"): "a later layout of trust.yaml, which only a later claudestra would hold",
    ("unit", "subprocess"): "systemd, which no test may ask anything of",
    ("no_real_login_unit", "run"): "what the stand-in for systemd answers, in the test of an install that fails",
    ("unit", "claude_path"): "where claude is installed on the machine running the tests",
    ("unit.shutil", "which"): "what is installed on the machine running the tests",
    ("claude_fs_mod.shutil", "which"): "what is installed on the machine running the tests",
    ("checks", "claude_agents"): "the real claude, which a doctor check runs",
    ("claude_version", "current"): "the version of the real claude",
    ("caller_mod", "login_invocation"): "systemd's record of the login unit's invocation",
    ("updates", "latest"): "the network, which no test may reach",
    ("updates", "refresh_later"): "a background process that reaches the network",
    ("updates", "source"): "how this copy of claudestra was installed",
    ("guard", "MANAGED"): "the machine's managed settings, under /etc",
    ("guard.sys", "executable"): "the Python the guard hook is written to run under",
    ("sys.stdin",): "what is typed at a prompt that reads a line",
    ("portable", "move_into"): "a move that fails part of the way, to see what is put back",
    ("items_ops", "write"): "a write that fails, to see what is put back",
    ("staff_ops", "set_name"): "a write that fails, to see what is put back",
    ("staff_ops", "set_description"): "a write that fails, to see that the failure is logged",
    ("staff_ops", "restore"): "an undo that fails, to see that the rest are still made",
    ("lt", "push"): "a copy to the other machine that fails part of the way",
    ("lt", "helper"): "an answer from the other machine that is not what was sent",
    ("metrics", "scan"): "counts that a second read would have to repeat, to see that it does not",
    ("runner", "started"): "a change made by someone else while a step waits with the lock released",
    ("Lock", "held"): "proof that attaching takes no lock",
    ("Attach", "apply"): "attaching, which would hand the test's terminal to tmux",
}


def test_a_test_replaces_a_part_of_claudestra_only_for_a_reason_written_here():
    replaced = set()
    for file in Path(__file__).parent.glob("*.py"):
        for n in ast.walk(ast.parse(file.read_text())):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "setattr":
                *target, _ = n.args
                replaced.add(tuple(a.value if isinstance(a, ast.Constant) else ast.unparse(a) for a in target))
    assert replaced == set(REPLACED)
