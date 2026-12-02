# claudestra: usage

This document covers claudestra's commands and how they behave. See the [README](../README.md) to install and set up claudestra, and [design.md](design.md) for who may run what. Run any command with `-h` for its full list of options.

## Basics

The command is `claudestra`, also installed as the shorter `clost`, which this document uses.

- Any argument that names a session, staffer, trash entry, machine, folder, or choice can be given on the command line. At a terminal you can leave it out and pick from a list. Without a terminal, as when a session runs claudestra, you must give it.
- A session can be named by its full ID, an ID prefix of 8 or more characters, a Remote Control ID, a background job's short ID, its title, or, for a staffer, its name on the staff.
- Every command that changes something prints its plan first and asks for confirmation. `--dry-run` (`-n`) stops after the plan, and `--yes` (`-y`) skips the question. A session is never asked, so it must pass `--yes`.
- Every reading command takes `--json`.
- A bare group, such as `clost session`, shows its help. Bare `clost` at a terminal opens a menu of every command.
- When a session runs claudestra, it runs in restricted mode and prints a line saying so on stderr. Commands reserved for you are refused.

## Reading

| Command | Shows |
| :--- | :--- |
| `clost show SESSION` | One session in full: its names, staff file, scope, folder, state, runs, and jobs. |
| `clost summary SESSION` | Whether a session is finished: the prompts you typed, a count of messages other sessions relayed, its subagents and compactions, and its last reply. A session can read only the sessions below it and its peers (design.md §3). |
| `clost whoami` | Who claudestra takes you to be, your scope, your manager, and what you may do. |
| `clost permissions` | The rule for every action that changes something, with your `trust.yaml` changes marked `*`. |
| `clost doctor` | Checks every fact about Claude Code's files that claudestra relies on, and its own setup. |
| `clost audit` | What needs attention: forks, subagent copies, links, orphans, stale state, and staffers whose conversation is gone. `--fix` fixes what is safe to fix. |
| `clost check` | `trust.yaml` and the staff files, checked against this machine. |
| `clost log [SESSION]` | What claudestra has done on this machine: who did what to which session, and when. |

`doctor` warns "unchecked versions" after most Claude Code updates. This is expected and usually harmless, because any check that matters fails on its own if a fact claudestra relies on changes.

## Sessions

`clost session list` (also `ls`) shows every session on this machine, staffers first, with its state, folder, and last activity.

**Starting and stopping.** `start`, `stop`, and `restart` run sessions in claudestra's own tmux session, with Remote Control on. With several sessions, each plan is shown before a single question. `stop` refuses a session in the middle of a turn unless you pass `--force`. A session you started yourself, outside claudestra's tmux, is listed but never stopped.

**Watching a session.**

- `peek SESSION` prints the end of a running session's screen without attaching, which is useful to see whether it is waiting on a question or a permission prompt. Like `summary`, it is for those above the session and its peers.
- `wait SESSIONS` waits until the sessions are idle or stopped, for example after briefing a staffer.
- `attach [SESSION]` (you only) opens claudestra's tmux at that session's window, or the whole tmux session if none is given. Press Ctrl-b d to detach. Attaching does not move anyone else who is attached.

**Typing and renaming.**

- `type SESSION TEXT` types one line into a session running in claudestra's tmux and presses Enter. It refuses a session in the middle of a turn, or one with unsent text in its prompt, so it never sends or overwrites what someone was writing.
- `rename SESSION NAME` renames a session as `/rename` does. For a running session, claudestra types `/rename` into its window, so the session must be running in claudestra's tmux. A staffer's staff file follows the rename.

**Starting a new session.** `spawn FOLDER` starts a new session in claudestra's tmux, in that folder, with Remote Control on. `--prompt` gives its first prompt, and `--name` its name. With `--staff`, which also needs `--description`, the new session is hired as a specialist before it starts, and the hire is undone if the session fails to start. When a session spawns another, the new session is always hired; only you can spawn a session that is not on the staff. A spawned session starts in your default permission mode.

**Moving a session to another folder.** `move SESSION FOLDER` refiles a stopped session under another folder, as if it had always run there. Use it when you have moved or renamed a project folder. A session tagged `folder-bound` can only move within the tagged folder. `--exact` rewrites only the launch folder, for a session that also worked in that folder's subfolders, and `--copy-memory` copies the project's auto-memory too, adding only files the destination lacks.

## Compaction

`clost session compact SESSION` compacts a session's conversation.

- For a running session with claudestra's plugin loaded, claudestra asks the plugin, which has the session update its records first. Without the plugin, claudestra types `/compact` into the session, which must be running in claudestra's tmux.
- For a stopped session, claudestra starts it, compacts it, and stops it again. This is discouraged, because it means paying to cache the conversation twice; compact a staffer before stopping it instead.
- A context under 100K tokens is refused, since compacting it saves little. `--force` compacts it anyway.

For staffers, the plugin also handles compaction on its own:

- A `/compact` typed into a staffer waits one turn, in which the staffer updates its open items and, if it has one, its state file. The plugin compacts it as soon as that turn ends, with the instructions the `/compact` gave. Typing `/compact` again during that turn compacts at once.
- A `/compact` under 100K tokens is refused once. Typing it again within two minutes compacts anyway.
- Past the plugin's `compact_at` option, 300K tokens by default, the plugin has the staffer update its records and then compacts it, between turns. Set it to 0 to turn this off.
- Automatic compaction is never held. Instead, at 90% of the point where Claude Code compacts on its own, the staffer gets a note to update its records.

## The staff

`clost staff list` (also `ls`) shows the staff on every machine, with the machine each staffer lives on, or `gone` for a staffer whose conversation Claude Code has deleted.

- `--scope device,folder` filters by scope.
- `--resident`, `--non-resident`, and `--visitors` (staffers from another machine with a folder here) filter by machine, and combine with each other.
- `--tree` shows who manages whom on this machine.

**Hiring.** `staff hire SESSION` puts a session on the staff. Its name defaults to the session's title and its folder to where the session is filed, and `--description` is required. A session cannot hire itself.

**Dismissing.** `staff dismiss STAFFER` takes a staffer off the staff without touching its session, and keeps its staff file and any scope it holds, so hiring it again restores both. claudestra refuses to dismiss a staffer that is running in its tmux or that starts at login on any machine. Dismiss a staffer before trashing its session.

**Describing.** `staff describe STAFFER TEXT` changes what a staffer works on. A staffer can describe itself.

**Rotating.** `staff rotate STAFFER --reason "..." --prompt "..."` gives a staffer a new session and keeps its name, description, folders, scope, autostart, and open items. The old session goes to the trash if it still has a transcript here, and is recorded in the staffer's history. Use it mainly for a staffer whose conversation is gone, as when Claude Code deletes a transcript idle past its `cleanupPeriodDays`. The new session starts with only its staff file, so the `--prompt` brief should say where the work stands. Rotating a manager, an autostart staffer, or a staffer with tags of its own is reserved for you by default, since it changes `trust.yaml`, and so is rotating a staffer tagged `no-trash`, since it trashes the old session.

**History.** `staff history list STAFFER` shows the sessions a staffer had before, along with its hires, dismissals, renames, and descriptions on this machine. `staff history add` records a session the staffer gave up some other way. An old session ID still reaches the staffer.

**Staffers from other machines.** `staff local-folder assign`, `remove`, and `list-missing` give a staffer that lives on another machine a folder on this one, take it away, or list the staffers with none.

## Open items

`clost open-items list | get | search | add | update | delete | reassign` manages the open items of a manager's project. Each item has a title, a short description, a state (`open`, `waiting`, or `blocked`), what it waits on (`user`, `upstream`, or a staffer), the specialist holding it, and where the project tracks it in detail. An item is a summary and a pointer, not a copy of the project's own tracker.

- `list` shows the caller's project by default: a manager's own items, or the items a specialist holds. Name a staffer to see its project, or use `--all` for every manager's, on every machine. `--waiting-on user` shows what is waiting on you.
- `get` shows one item, and `search` finds text in a project's items.
- `add`, `update`, and `delete` are for the project's manager and for you. A specialist reports to its manager, which deletes the item once it has checked the work is done.
- `reassign` moves an item to another manager on this machine, or to a specialist held in its manager's project.
- Items are named by their ULID, or by its last 6 or more characters.

## The trash

Claude Code has no command to delete a single session. `clost trash add SESSION` moves a session and every file keyed by it to claudestra's trash, `trash restore` puts it back exactly, and only `trash purge` deletes. `trash list` shows what is there.

`trash add` refuses:

- a running session, including one that is open but idle;
- a session written to in the last few minutes, in case it crashed and is about to be resumed;
- a staffer, which you dismiss first.

A session tagged `no-trash` can only be trashed by you. With several sessions, `trash add` trashes all of them or none.

`trash purge` deletes the entries you name, or every entry matching `--older-than DAYS`, `--moved` (copies left behind when `machine send` or `fetch` moved a session), or `--moved-to HOST`. With none of these, it lets you tick entries from a list. A bulk purge skips entries tagged `no-purge`; name one to delete it.

## Other machines

`clost machine list` shows the machines in `trust.yaml`. `machine send SESSION HOST` and `machine fetch SESSION HOST` (you only) move a stopped session to or from another machine over SSH. Only a machine with an `ssh` address in `trust.yaml` accepts connections, so run the transfer from the other machine. The destination folder comes from the staffer's staff file for that machine, or from `--to`. `send` asks you to type the session's full ID. A session tagged `machine-bound` or `folder-bound` never leaves its machine. `--copy-memory` copies the project's auto-memory too.

## Trust and permissions

`clost trust show` prints `trust.yaml`. Its other commands change it, and are reserved for you unless you delegate them (design.md §4):

- `trust grant SESSION device|folder` and `trust revoke SESSION` grant and take away a scope;
- `trust autostart add|remove STAFFER` sets which staffers start at login on this machine;
- `trust machine add|remove` adds a machine, or takes one away;
- `trust permissions allow ACTION WHO`, `deny ACTION WHO`, and `reset [ACTION [WHO]]` change the permission rules;
- `trust migrate` rewrites `trust.yaml` in the layout this version of claudestra writes (below).

## Tags

Tags limit what can be done to particular sessions; design.md §5 lists them and what each refuses. Tag a folder to cover every session in it, or tag a single session.

- `clost trust tag add [TAGS] --folder FOLDER` or `--session SESSION` adds tags. Use `--machine HOST` to tag a folder on another machine, given as a path there. At a terminal, leave out the target or the tags to pick them.
- `clost trust tag remove [TAGS]` takes tags off. At a terminal with no target given, it lists only what is tagged, and then only the tags it has.
- `clost trust tag list` shows every tagged folder, on every machine, and every tagged session.

`clost session list` shows each session's tags, including the ones it inherits from its folders.

## Updating trust.yaml

`trust.yaml` records the version of its layout. When an update to claudestra changes the layout, the first command you run at a terminal shows what a migration would change and asks whether to do it now. You can also run `clost trust migrate` yourself. Until `trust.yaml` is migrated, claudestra reads it as it is but refuses to change it, and an older claudestra on another machine refuses a newer `trust.yaml` and asks you to update it.

## Preferences

`clost preferences` shows your preferences, and `clost preferences KEY VALUE` (you only) sets one. Sessions follow them, and ask you about any that are not set.

| Preference | Values |
| :--- | :--- |
| `finished-transcripts` | Once a session's work has gone out, `keep` its conversation, treat it as `disposable`, or `ask`. Unset means `ask`. |
| `fan-out-model` | When a session runs many subagents, use the `same` model, a `cheaper` one for a heavy fan-out after showing the projected cost, or `ask`. Unset means `ask`. |
| `device-scopes-machine-bound` | `yes` (the default): a device scope is never moved to another machine or given a folder on one. `no`: allowed, with a warning. |
| `update-reminders` | `yes` (the default) or `no`: a reminder at your terminal, at most once a day, when a newer release is out. |

## Installing and removing

`clost setup` (you only, at a terminal) walks through every step not yet done, showing each plan and asking first: this machine in `trust.yaml`, the guard, Remote Control, a device-scope manager that starts at login, the login unit, shell completion, and your preferences. Run it again at any time; it skips what is done.

`clost install guard | remote-control | login-unit | completion` installs one part at a time:

- `guard` adds the deny rules and hook that keep sessions out of claudestra's config folder. `--managed` prints a managed-settings drop-in to install as root instead.
- `remote-control` turns Remote Control on in your Claude Code settings.
- `login-unit` installs the systemd user unit that runs `clost autostart` at login. Reinstall it if `claudestra` or `claude` moves.
- `completion` installs completion for `claudestra` and `clost` in zsh, bash, or fish. `--print` prints the script instead, for a shell you set up by hand.

The plugin installs the guard and completion whenever a session starts.

`clost uninstall` (you only) takes out the guard, shell completion, and the login unit, and keeps your config folder. After that, disable the plugin, or the next session puts the guard back, and run `uv tool uninstall claudestra`.

## Configuration

claudestra keeps everything in `$XDG_CONFIG_HOME/claudestra/` (normally `~/.config/claudestra/`): `trust.yaml`, the staff files in `staff.d/`, the open items in `open-items.d/`, `preferences.yaml`, and the guard. Paths that differ between machines are recorded for each machine, so you can sync the folder between them, for example with Syncthing. Change it only through claudestra's commands; the guard refuses a session's tool calls into it.
