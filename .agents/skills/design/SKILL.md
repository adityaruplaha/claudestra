---
name: design
description: Use before adding a mechanism, a module, a base class, a helper that several files will share, or a value that passes between layers in claudestra, and whenever a change seems to need a second way of doing something the code already does. Gives the layers, the pattern each mechanism is, and how to tell that a change departs from them.
---

# Keeping to claudestra's design

`AGENTS.md` states the rules and `docs/architecture.md` describes how each mechanism works. This skill is how to apply them to a change.

## 1. Find the layer

A module imports only from the layers below it. The order, highest first:

1. `cli/`
2. `actions/`
3. `checks.py`
4. `ops/`
5. `session.py`
6. `context.py`
7. `runners/`
8. `caller.py`, `config.py`, `model.py`, `transport.py`
9. `config_file.py`, `preferences.py`, `proctree.py`, `trust.py`
10. `audit_errors.py`, `layouts.py`, `lock.py`, `paths.py`, `plan.py`, `remote_helper.py`, `schema.py`
11. `claude_fs.py`, `clock.py`, `typer_internals.py`, `versions.py`
12. `errors.py`, `portable.py`, `vocabulary.py`

`[tool.importlinter]` in `pyproject.toml` is the authority, and `uv run lint-imports` checks it. A new top-level module is added to that list in the lowest layer its imports allow; the contract is exhaustive, so a module left out fails the check.

Decide where code goes by what it knows:

- It parses arguments, asks a person, or words output: `cli/`.
- It decides whether something may happen, and in what order: an action.
- It reads or writes files, and knows nothing of who asked: `ops/`.
- It runs or watches a program: `runners/`.
- It knows the format of one of Claude Code's files: `claude_fs.py`, and nowhere else.

When an import would go upwards, the code is in the wrong layer or the value it needs should be passed in. An import inside a function, to get round a cycle, is the same problem hidden; `tests/test_design.py` lists the three that exist and fails on a fourth.

## 2. Name the pattern, then use the one that is here

| Concern | Pattern | Where it lives |
| :--- | :--- | :--- |
| A change | Command, run by a template method | `actions/base.Action.perform` |
| What a process works with | Composition root; ports and adapters | `context.Context`; `ClaudeFS`, `Tmux`, `Transport`, `Clock`, `Lock`, `Paths` |
| Who may do what | Relationship-based access control, decision apart from enforcement | `actions/permissions.py` decides, `perform` enforces |
| A change of several parts | Compensating actions on one undo stack | `ops/common.Undo`, `actions/steps.py` |
| Showing before doing | Plan, then apply | `plan.Plan`, `Action.plan` and `apply` |
| What a piece of work found or did | Result type: a tagged union of frozen classes | `runners/__init__.py`, `plan.Did` |
| A file claudestra keeps | Repository per kind; parse into a model; migrations as ordered steps | `config_file.ConfigFile`, `config.py`, `layouts.py` |
| What was done | Audit trail of structured events | `ops/common.LogEntry`, written by `perform` |
| A closed set of words | Enumeration | `vocabulary.py` |
| The command line | Thin adapter; presentation apart from logic | `cli/select.py`, `cli/prompt/`, `cli/output.py`, `cli/listing.py` |
| Two programs that must agree | Interface described once, the other side generated and checked; versioned messages | `cli/describe.py`, `plugin/generate.py`, `ops/compact.py` |
| A solved problem | The library that solves it | `packaging`, `filelock`, pydantic, Textual |
| A test's world | Builders and fakes, handed in as adapters | `tests/conftest.py` |

If the change fits a row, use that mechanism as it is. If it almost fits, extend the mechanism so that every user of it gains the extension; do not write a variant beside it. If no row fits, look for an established library before writing anything, and say in the change which pattern the new code is and why nothing here or in a library served. A new runtime dependency is the owner's decision.

## 3. Signs that a change departs from the design

- A function returns a sentence and its caller looks inside the sentence. Return a value with fields, and word it at the edge.
- A function returns a `dict` whose keys the caller must know. Make it a frozen dataclass or a pydantic model.
- An attribute starts as `None` or `""` and is filled in later by another method. Compute it where it is needed, or declare it without a value and set it in the one method that every path runs first.
- A string is compared with a literal that names one of a fixed set. Add or use a member in `vocabulary.py`.
- A function takes `fs`, `paths` or `clock` only to hand it on. Above the context, read it from `Context.current()`; below it, the caller with the context passes it once.
- `os.environ` is read in a module that is not listed in `tests/test_design.py`. Read it once where the context is made and keep it there.
- A subclass of an action that is itself a subclass. Share the work in `ops/` or as a step.
- A `try`/`except` that puts files back. Push onto the `Undo` the action holds.
- A parameter, a branch or a module-level switch that only a test sets. Hand the test's stand-in to the context.
- A command that prints, or builds a table or a picker. Return a `Shown` or `Changes`, use a `Listing`, use a selector.

## 4. Check

`uv run lint-imports`, `uv run pyright` and `uv run pytest tests/test_design.py` hold most of the above. Where one fails, change the code; an entry added to an allow-list there needs a reason that would persuade someone reading it cold.

Then bring `docs/architecture.md` true for what changed, in the present tense, with no account of what it replaced.
