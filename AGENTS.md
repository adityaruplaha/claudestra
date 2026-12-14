# claudestra: notes for agents working on it

claudestra runs Claude Code sessions as a machine's long-lived staff, on one or more machines, with a chain of command: it keeps track of every session, starts and stops them in tmux, and decides who may manage whom. `docs/design.md` gives its rules and what it does not do, `docs/architecture.md` how it is built, and `docs/usage.md` the commands. Read this file in full before changing anything, and the skill for the kind of change (the table at the end) before the first edit.

## Working here

- **Python with uv.** `uv sync` sets up the environment; nothing is installed with pip. A dependency is added with `uv add`, as a range, and `uv.lock` is committed. A new runtime dependency is the owner's decision: ask before adding one.
- **Before every commit**, all of these pass:

  ```
  uv run pytest
  uv run ruff check
  uv run ruff format
  uv run lint-imports
  uv run pyright
  uv run python plugin/generate.py --check
  claude plugin validate --strict plugin
  claude plugin test plugin
  ```

  ruff is set to 120 columns in `pyproject.toml`. `lint-imports` holds the layers below, `pyright` the types of `src/`, and `generate.py --check` what the plugin holds of the command line. The tests that drive tmux use their own tmux socket and a stand-in for `claude`; none reads the real `~/.claude`.
- **Notes stay local.** Design drafts, research and handoffs go in `.agents/notes/`, which git ignores, since the repository is public. Tracked files describe the code as it is, in the present tense; commit messages say what changed and why.

## Words

- **Session**: any Claude Code session ID.
- **Staffer**: a session with a staff file, `staff.d/<session ID>.yaml`, giving its name, its folder on each machine and its job. A **manager** is a staffer with folder scope, a **specialist** one with no scope; a device scope is the machine's top manager under the user.
- **Agent** is not used for any of these, since Claude Code uses it for its own subagents; in code, `agent` means only Claude Code's.

## The layers

A module imports only from the layers below it. `[tool.importlinter]` in `pyproject.toml` gives the order exactly, and `uv run lint-imports` fails on an import that goes upwards.

- `cli/`: the command line. A module per command group parses arguments, finds the object, constructs an action, and returns its result; nothing else is decided here.
- `actions/`: one file per action. `base.py` holds `Action`, whose `perform` is the one pipeline; `steps.py` the steps an action is made of; `permissions.py` who may take what.
- `checks.py`: `claudestra doctor`.
- `ops/`: the work on files, with no permission checks of its own.
- `session.py`: `Session` and `Staffer`, which hold an ID and read everything else through the context.
- `context.py`: the one context per process, where its collaborators are made and kept.
- `runners/`: tmux, with no permission checks of its own.
- `caller.py`, `config.py`, `model.py`, `transport.py`, then `config_file.py`, `trust.py`, `proctree.py`, `preferences.py`: who is calling, the config, the records read from disk, the other machine.
- `schema.py`, `layouts.py`, `plan.py`, `lock.py`, `paths.py`, `audit_errors.py`, then `claude_fs.py`, `clock.py`, `versions.py`, `typer_internals.py`: the models, the values and the adapters the rest is built from.
- `errors.py`, `vocabulary.py`, `portable.py`: imported by everything, importing nothing of claudestra's.

## Rules the design depends on

Each is written so that a change which breaks it can be recognised. Most are held by a check; a change that needs an entry added to an allow-list in `tests/test_design.py` is breaking one, and needs its reason written there.

**Who may do what**

- **The subject comes from the process chain, never from an argument.** An action takes its subject from the context. A parameter that says who is calling is wrong.
- **Each action declares who may take it**, as its `who`, in its own file; `actions/permissions.py` works out relations and refuses, and `perform` is the one place that asks. `ops/` and `runners/` never check who is asking.
- **Restricted mode:** any Claude process in the chain refuses whatever is the user's alone, whoever the subject is taken to be.
- **The config is claudestra's to write.** `trust.yaml` changes through `staff scope`, `staff autostart`, `tags`, `machine`, `permissions` and `config migrate`, each the user's unless delegated; `staff.d/` through `staff hire`, `staff dismiss`, `session rename`, `session move` and `fix-name`. No session edits either directly.

**One way to do each thing**

- **Every change goes through `Action.perform`**, in its one order: the preamble, check, authorize, plan, the question, then inside the lock a fresh read, the same three again, apply, and the log. An action is constructed directly and varies the order only through its flags (`changes`, `locks`, `machine_known`, `asks_who`), never by defining `perform`. A change made by calling `ops/` from the command line, or an action run by calling its `apply`, skips the pipeline.
- **Plan, then apply.** `plan()` returns what will happen as data; `apply(plan)` does exactly that. What runs is the plan that was shown, so `apply` decides nothing `plan` did not. A dry run is the command line's affair: nothing below `cli/` takes a `dry` parameter.
- **What is done in parts is undone through the undo stack.** An action of several pieces runs them as steps (`actions/steps.py`) on one `ops/common.Undo`, each pushing what puts it back. A hand-written `try`/`except` that puts things back is a second mechanism.
- **A file claudestra keeps in a layout is read and written through its `ConfigFile`** (`config.py`), and the rest of the code holds its model. One of those files parsed anywhere else is a second reader; a new layout is a step in `layouts.py`.
- **A question is asked through `cli/prompt/`**, an object is selected through `cli/select.py`, a list is made by a `Listing`, and a result is printed by `cli/output.py`. A command that prints its own JSON, builds its own table or imports a prompt library is a second way.
- **The log is written by `perform`.** An action says what its entry holds through `logged()`; nothing else calls `write_log`.
- **The action tree is at most two levels deep:** `Action`, then `ReadOnlyAction` or `SessionAction` or a concrete action. What actions share goes in `ops/`, `runners/` or a step, not in further base classes.

**What the code is made of**

- **What crosses a layer is a typed value**: a dataclass, a pydantic model or an enumeration. A sentence that the caller parses, a plain dict whose keys the caller must know, or a placeholder for a value that is not there yet (an empty string, a `None` filled in later) is not one.
- **A closed set of words is an enumeration in `vocabulary.py`**, compared as its member. A string literal that spells a member is the sign of a missing one.
- **A fact about the process lives on the context**: the files, the machine, the paths, the clock, the lock, the tmux server, the transport, the caller. It is not passed down by hand through several calls, kept in a module-level variable, or read from the environment in a module that happens to need it.
- **Read fresh.** The model and the config are read from disk and read again inside the lock before an action runs, and after it. Nothing caches them across a change.
- **Nothing in `src/` exists for the tests' sake.** A test builds a world and hands the context its stand-ins (`tests/conftest.py`); a parameter, a branch or an environment variable that only a test uses is a seam, and a `monkeypatch.setattr` on a part of claudestra is nearly always one too.
- **`portable.py` and `remote_helper.py` import the standard library alone**, since they run on the other machine as one script.
- **Types are part of the work.** `pyright` passes on `src/` with no error; an ignore names the rule it silences and says why.

**Before writing a mechanism**

Name the pattern it would be. If the repository has it (`docs/architecture.md` §11 lists each with where it lives), use that one. If it does not, use an established library that does. If neither fits, say why in the change, before the code. A second, slightly different way of doing something the code already does is how a design is lost.

## Which skill for which change

The skills are in `.agents/skills/`, one folder each; read the one for the change before making it.

| The change | Skill |
| :--- | :--- |
| Anything that adds a mechanism, a module or a type that crosses a layer | `design` |
| A new command, option or action | `adding-a-command` |
| A new field, file or layout version in the config | `config-files` |
| Writing or changing tests | `testing` |
| The plugin's tools, hooks or skills, or the compaction channel | `plugin` |
| A release | `releasing` |
