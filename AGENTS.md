# claudestra: notes for agents working on it

claudestra runs Claude Code sessions as a machine's long-lived staff, on one or more machines, with a chain of command: it keeps track of every session, starts and stops them in tmux, and decides who may manage whom. `docs/design.md` gives its rules and what it does not do, `docs/architecture.md` how it is built, and `docs/usage.md` the commands.

## Working here

- **Python with uv.** `uv sync` sets up the environment; nothing is installed with pip.
- **Before every commit:** `uv run pytest`, `uv run ruff check` and `uv run ruff format` (120 columns, set in `pyproject.toml`). The tests that drive tmux use their own tmux socket and a stand-in for `claude`; none reads the real `~/.claude`.
- **Notes stay local.** Design drafts, research and handoffs go in `.agents/notes/`, which git ignores, since the repository is meant to be public. Tracked files describe the code as it is; commit messages say what changed and why.

## Words

- **Session**: any Claude Code session ID.
- **Staffer**: a session with a staff file, `staff.d/<session ID>.yaml`, giving its name, its folder on each machine and its job. A **manager** is a staffer with folder scope, a **specialist** one with no scope; a device scope is the machine's top manager under the user.
- **Agent** is not used for any of these, since Claude Code uses it for its own subagents; in code, `agent` means only Claude Code's.

## How the code is laid out

- `context.py`: the one context per process (`Context.current()`), where the process's collaborators are made and kept: Claude Code's files, this machine, the trust config, claudestra's own folders (`paths.py`), the tmux server (`runners/tmux.py`), the other machine's transport (`transport.py`), the clock every wait runs on (`clock.py`), the `claude` to run, and where the call came from (`caller.Origin`, one read of the process chain), which gives the subject and the Claude processes in the chain (`chain`, `restricted`). `Context.production` makes the real ones; the tests build a context by keyword from their own (`tests/conftest.py`, `Home`).
- `session.py`: `Session(session_id)`, which holds only its ID and reads everything else through the context, and `Staffer(Session)`, a session on the staff, which adds what needs its staff file (scope, managers, `fix_name`). Their methods are factories for the actions on them. `Context.session(ref)` always gives a plain `Session`, for code that does not care; such code asks `on_staff` and guards explicitly. `Context.staffer(ref)` gives a `Staffer` or refuses, for code that needs one.
- `actions/`: one file per action. `base.py` holds `Action` (whose `perform` method fixes the order every action is checked, authorized, confirmed and run in), `SessionAction` and `ReadOnlyAction`; `steps.py` holds `Step` and `Steps`, the one way an action made of several pieces of work runs them, each step pushing what puts it back onto the action's undo stack (`ops/common.Undo`, a `contextlib.ExitStack`), and a step that waits on another process running with the lock let go (`lock.py`). Every action declares who may take it as its `who`, one rule from `permissions.py` (`Relations`, `ToFolder`, `Kinds` or `Anyone`), which also works out the relations and refuses with the reason, and any `sub_rules` (`SubRule`: a rule applied in place of `who` where its named condition holds, with its own key and label); `claudestra permissions list` prints every changing action's rule. An action varies `perform` through its `changes`, `locks` and `machine_known` flags, never by overriding it.
- `audit_errors.py`: what `claudestra audit` finds, one class per kind of problem; one that claudestra can fix safely returns the fixing action from `fix()`, which `audit --fix` takes.
- `ops/` and `runners/`: the work on files and on tmux, with no permission checks of their own.
- `config_file.py` and `config.py`: the one way a config file is read, written, versioned and changed (`ConfigFile`), and each kind declared once on it (`TRUST`, `STAFF`, `PREFERENCES`, `OPEN_ITEMS`, `MANIFEST`): its model in `schema.py`, its layout and steps in `layouts.py`, its header, and what a failing entry costs. A change is an edit from the model to the model (`ops/trust_file.py` and `ops/staff.py` name them), given to `change`, which returns the file's text before it for `restore`. A new layout version of a kind is its number and one step in `layouts.py`.
- `cli/`: one module per command group (`session.py`, `staff.py`, `tags.py`, …) and `top.py` for the commands about claudestra itself, the machine or the caller. Each parses arguments, finds the object, calls a factory, and returns its result: a reading action's as an `output.Shown`, a change's as `output.Changes`, which performs each action; `cli/output.py` prints every result, as text or as JSON with `--json`, and no command prints its own JSON. Every argument naming a session, staffer, trash entry, machine, folder or choice is taken through `cli/select.py`, which uses it as given, picks it at a terminal from a list the command narrows, or refuses off one; no command builds a picker of its own. Every list is made by a `Listing` in `cli/listing.py`, a table or JSON with `--json`, and the cells that recur in lists and pickers alike are made there; no command builds a table of its own.

## Rules the design depends on

- **The subject comes from the process chain, never from an argument.** An action takes its subject from the context.
- **Each action declares who may take it**, in its own file; `actions/permissions.py` works out relations and refuses. `ops/` and `runners/` never check who is asking.
- **Restricted mode:** any Claude process in the chain refuses whatever is the user's alone, whoever the subject is taken to be.
- **Read fresh.** The model and the config are read from disk and read again inside the lock before an action runs, and after it.
- **The action tree is at most two levels deep:** `Action`, then `ReadOnlyAction` or `SessionAction` or a concrete action. What actions share goes in `ops/` and `runners/`, not in further base classes. An action taken as a part of another (`steps.Part`) that can be put back says so with `reversible` and overrides `undo()`; `Action.__init_subclass__` refuses one that does not, or that declares no `who`.
- **The config is claudestra's to write.** `trust.yaml` changes through `staff scope`, `staff autostart`, `tags`, `machine`, `permissions` and `config migrate`, each the user's unless delegated; `staff.d/` through `staff hire`, `staff dismiss`, `session rename`, `session move` and `fix-name`. No session edits either directly.
