---
name: adding-a-command
description: Use when adding a command, an option or an argument to claudestra, or a new action behind one, or when changing who may take an action. A recipe from the action's file to the command line, the permission tables, the plugin's tools and the documents, with the checks that hold each step.
---

# Adding a command

A command is a thin function under `cli/` that constructs an action; the action is where everything is decided. Work in this order, and read `actions/staff_describe.py` with its command in `cli/staff.py` as the smallest complete example.

## 1. The action, in a file of its own under `actions/`

Name the file for the command (`staff_describe.py` for `staff describe`). The class extends `SessionAction` if it acts on one session, `Action` otherwise, and `ReadOnlyAction` if it changes nothing. It declares:

- `verb`: the command as it is typed, without `claudestra`. It names the action in the log, in `permissions`, and in refusals.
- `who`: one rule from `actions/permissions.py`. `Relations` for an action on a session, by the caller's relation to it; `Kinds` for an action on anything else; `ToFolder` or `ByFolder` where the session is not on the staff yet and a folder stands for it; `Anyone` only for reading. Choose the narrowest set the design allows: an action otherwise the user's alone is `frozenset({Relation.USER})`, with what the config may add as `grantable`.
- `needs`: the `doctor` checks it depends on, `[]` if none, `FS_CHECKS` from `actions/base.py` if it changes session files.
- `__init__`: takes the object and the options as plain typed values, and calls `super().__init__(obj)`. It never takes who is calling.
- `check()`: raise `Refused` with a sentence saying why and what to do instead; raise `Unchanged` where the change is already in place.
- `plan()`: return `Plan.of(lines, facts)`. The lines are what a person is shown; the facts are everything `apply` needs, as plain values (strings, numbers, tuples, frozen dataclasses), so that two plans compare equal exactly when they would do the same thing.
- `apply(plan)`: do what `plan.facts` says, by calling `ops/` or `runners/`, and return what was done as a value (`None`, a `Did`, or a result class of its own). It reads nothing that `plan` did not put in the facts.
- `logged(plan, result)`: return a `Logged` where the plan's lines are not the right detail for the log.

An action that only reads implements `run()` and returns a frozen dataclass.

Do not define `perform`, call `write_log`, take the lock, ask a question, or take a `dry` parameter: `perform` does the first three, and the command line the rest. If the action has several pieces, some of which must be put back when a later one fails, or one of which waits on another process, build it from steps (`actions/steps.py`) on an `Undo`; `actions/session_start.py` is the example. If a case of the command needs a rule of its own, declare a `CaseRule` in `cases`, with a `Case` from `vocabulary.py` and a condition that is a named function, as `actions/staff_rotate.py` does.

The module is found by itself: `actions.load_all()` imports every file in the folder.

## 2. The work, in `ops/` or `runners/`

What touches files goes in `ops/`, what runs a program in `runners/`. Neither checks who is asking, and both return typed values. A file claudestra keeps is changed through its `ConfigFile` (see the `config-files` skill).

## 3. The command, in the group's module under `cli/`

```python
@staff_app.command()
def describe(
    ctx: typer.Context,
    staffer: Annotated[str | None, STAFFER.argument] = None,
    description: Annotated[str | None, typer.Argument(help="...", show_default=False)] = None,
) -> Changes:
    """One line of help, saying who may run it."""
    st = Staffer.find(STAFFER.get(staffer))
    changes = Changes()
    changes.one(st.staff_file.name, Describe(st, description=DESCRIPTION.get(description)), said="described")
    return changes
```

- An argument that names a session, a staffer, a trash entry, a machine, a folder or a choice is declared as `Annotated[<type> | None, X.argument]` with a selector `X` from `cli/select.py`, and read with `X.get(value)`. Narrow a selector with `X.where(...)`. A new kind of thing to select is a new `Selector` there.
- A changing command returns `Changes`: `one` for one action on one thing, `each` for the same action on several. A reading command returns `Shown`, and a list is a `Listing` from `cli/listing.py`.
- The command does not print, does not read `--json`, `--yes` or `--dry-run`, and declares none of them.
- A closed set of values for an option is an enumeration from `vocabulary.py` as the parameter's type.

## 4. The permission tables

`docs/design.md` §4 has a row for every changing action, and `tests/test_design.py` holds the tables to what the actions declare. Add the row, and for a rule the config may extend, the row in the table of what may be added.

## 5. The plugin

1. `uv run python plugin/generate.py` writes the command's description into `plugin/hooks/commands.ts`.
2. In `plugin/hooks/tools.ts`, give the command a tool, or name it in `ABSENT` with the reason (the user's alone, needs a terminal). The plugin's tests fail on a command with neither.
3. `plugin/skills/cli/SKILL.md` lists the commands; `tests/test_plugin.py` fails if a skill names a command or an option that does not exist.

See the `plugin` skill.

## 6. Tests and documents

- Test the action through `perform()` on a `Home` (see the `testing` skill): that it does the thing, each refusal, and who may and may not take it.
- If its output is one that scripts or sessions read, add it to a scenario in `tests/test_golden.py` and write the files with `uv run pytest tests/test_golden.py --write-golden`; read the diff.
- `docs/usage.md` gains the command, in the section for its group. `README.md` only if it is one of the few commands shown there.

## 7. Check

Run every check in `AGENTS.md`. Then run the command itself, in the checkout, with `uv run clost <command> --help` and with `--dry-run`.
