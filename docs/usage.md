# claudestra: usage

This document covers claudestra's commands and how they behave. See the [README](../README.md) to install and set up claudestra, and [design.md](design.md) for who may run what. Run any command with `-h` for its full list of options.

## Basics

The command is `claudestra`, also installed as the shorter `clost`, which this document uses.

- Any argument that names a session, staffer, trash entry, machine, folder, or choice can be given on the command line. At a terminal you can leave it out and pick from a list. Without a terminal, as when a session runs claudestra, you must give it.
- A session can be named by its full ID, an ID prefix of 8 or more characters, a Remote Control ID, a background job's short ID, its title, or, for a staffer, its name on the staff.
- Commands are grouped by what they act on: `session`, `staff`, `tags`, `open-items`, `trash`, `machine`, `permissions`, `preferences`, and `config`. Commands about claudestra itself, the machine as a whole, or the caller, such as `setup`, `doctor`, and `whoami`, are not in a group.
- Every command that changes something prints its plan first and asks for confirmation. `--dry-run` (`-n`) stops after the plan, and `--yes` (`-y`) skips the question. A session is never asked, so it must pass `--yes`.
- `--json` prints JSON, errors included, a mistyped option or argument as much as a refusal. A reading command prints what it read; a changing command prints `{"dry_run": …, "changes": […]}`, one entry for each thing it acted on with its `plan`, whether it was `done`, what it reported (`report`, `result`), or why it was `refused`. `audit --fix` adds what it found, as `findings`, and `doctor`, when it offers to turn Remote Control on, the checks, as `checks`. `install guard --managed` and `install completion --print` give their text under `drop_in` and `script`. At a terminal a change with `--json` needs `--yes`, since its plan is not shown. A command with no JSON form (`session attach`, `setup`, `config show`) refuses `--json`.
- What claudestra offers rather than what it is asked for (`setup`'s steps, migrating an older config before a command, `doctor`'s offer to turn Remote Control on) shows its plan and asks at a terminal; a no passes it over, `--yes` takes it without asking, and `--dry-run` shows the plan and stops. Two offers stand beside a command about something else, and `--yes` does not take them: the migration before a command, left for `config migrate`, and `doctor`'s Remote Control, left for `install remote-control`, since `doctor` is a check. Where the migration could not be made yet (another machine does not read the new layout, or the caller may not migrate), it is not offered: a terminal gets one line saying so and naming `config migrate --dry-run`, which gives the reason, and a session nothing.
- `--json`, `--yes`, and `--dry-run` can go before the command or after it: `clost --json session list` and `clost session list --json` are the same.
- A command given several sessions or entries treats each as a separate action: it shows every plan, asks once, does the ones it may, and reports the rest. A change to one thing, such as `tags --set`, happens in full or not at all.
- A bare group, such as `clost session`, shows its help. Bare `clost` at a terminal opens a menu of every command.
- When a session runs claudestra, it runs in restricted mode and prints a line saying so on stderr. Commands reserved for you are refused.

## Reading

| Command | Shows |
| :--- | :--- |
| `clost session show SESSION` | One session in full: its names, staff file, scope, folder, state, runs, jobs, and how far its conversation has grown. |
| `clost session summary SESSION` | Whether a session is finished: the prompts you typed, a count of messages other sessions relayed, its subagents and compactions, and its last reply. A session can read only the sessions below it and its peers (design.md §3). |
| `clost whoami` | Who claudestra takes you to be, your scope, your manager, and what you may do. |
| `clost permissions list` | The rule for every action that changes something, with your `trust.yaml` changes marked `*`. |
| `clost doctor` | Checks every fact about Claude Code's files that claudestra relies on, and its own setup. |
| `clost audit` | What needs attention: forks, subagent copies, links, orphans, stale state, and staffers whose conversation is gone. `--fix` fixes what is safe to fix: it brings a staffer's name into step with its session's title, and removes a project folder that holds nothing. |
| `clost config check` | `trust.yaml`, the staff files, and `preferences.yaml`, checked against this machine. |
| `clost config show` | `trust.yaml` as claudestra reads it, with each session's current name. |
| `clost log [SESSION]` | What claudestra has done on this machine: who did what to which session, and when. |

`doctor` warns "unchecked versions" after most Claude Code updates. This is expected and usually harmless, because any check that matters fails on its own if a fact claudestra relies on changes.

## Sessions

`clost session list` shows every session on this machine, staffers first, with its state, the Claude Code version a running one runs (marked `outdated` where it is older than the `claude` a start would run), its folder, and last activity, and how far its conversation has grown: the transcript's size, the context in use at its last response, how many times it was compacted and how long ago the last was, and its age. These are numbers only; a session that has grown large or old is one to consider rotating (`staff rotate`). `session show` adds what the transcript grew by since the last compaction, along with the Claude Code versions it ran, the folders it worked in, its cost, its subagents, and the messages it received by origin.

**Starting and stopping.** `start`, `stop`, and `restart` run sessions in claudestra's own tmux session, with Remote Control on. With several sessions, each plan is shown before a single question. A running staffer is first given a turn of its own, through claudestra's plugin, in which it brings its records (its open items, and its state file if it has one) up to date, and is stopped once that turn ends; a staffer whose plugin is missing or too old for that turn is stopped anyway, with a note that its records were not brought up to date. `--compact` compacts it after the same records turn, before it stops, and so does every stop where the `compact-when` preference is `every-stop`. `stop` refuses a session in the middle of a turn, since its records turn cannot start; `session wait` for it, or pass `--force` to stop it at once with no records turn. A session you started yourself, outside claudestra's tmux, is listed but never stopped. `restart` stops as `stop` does. `restart --outdated` restarts every running staffer on an older Claude Code than the one a start would run, besides any you name, after an update; one whose session was written within `--recent-minutes` (10 by default) may be in use, so it is left alone and reported as refused, and naming it restarts it anyway. `start` and `restart` take `--effort`, how hard each session thinks from that start on (as `claude --effort` takes it); without it a session thinks as hard as it did. `start`, `restart` and `autostart` of a staffer with a rotation pending carry the rotation out instead of resuming it (Rotating, below). `--claude` runs the sessions a command starts with another claude than the one on `PATH`; only you and the login unit may give it, and the login unit starts sessions only through `autostart`.

**Watching a session.**

- `peek SESSION` prints the end of a running session's screen without attaching, which is useful to see whether it is waiting on a question or a permission prompt. Like `session summary`, it is for those above the session and its peers.
- `wait SESSIONS` waits until the sessions are idle or stopped, for example after briefing a staffer.
- `attach [SESSION]` (you only) opens claudestra's tmux at that session's window, or the whole tmux session if none is given. Press Ctrl-b d to detach. Attaching does not move anyone else who is attached.

**Typing and renaming.**

- `type SESSION TEXT` types one line into a session running in claudestra's tmux and presses Enter. It refuses a session in the middle of a turn, or one with unsent text in its prompt, so it never sends or overwrites what someone was writing.
- `rename SESSION NAME` renames a session as `/rename` does. For a running session, claudestra types `/rename` into its window, so the session must be running in claudestra's tmux. A staffer's staff file follows the rename.

**Starting a new session.** `spawn FOLDER` starts a new session in claudestra's tmux, in that folder, with Remote Control on. `--prompt` gives its first prompt, `--name` its name, `--model` the model it runs on, and `--effort` how hard it thinks (each as `claude` takes the option of that name; by default, claude's). With `--staff`, which also needs `--description`, the new session is hired as a specialist before it starts, and the hire is undone if the session fails to start. When a session spawns another, the new session is always hired; only you can spawn a session that is not on the staff. A spawned session starts in your default permission mode.

**Moving a session to another folder.** `move SESSION FOLDER` refiles a stopped session under another folder, as if it had always run there. Use it when you have moved or renamed a project folder. A session tagged `folder-bound` can only move within the tagged folder. `--exact` rewrites only the launch folder, for a session that also worked in that folder's subfolders, and `--copy-memory` copies the project's auto-memory too, adding only files the destination lacks.

## Compaction

`clost session compact SESSION` compacts a session's conversation.

- For a running session with claudestra's plugin loaded, claudestra asks the plugin, which has the session update its records first. Without the plugin, claudestra types `/compact` into the session, which must be running in claudestra's tmux.
- For a stopped session, claudestra starts it, compacts it, and stops it again. This is discouraged, because it means paying to cache the conversation twice; compact a staffer as you stop it instead (`session stop --compact`).
- A context under 100K tokens is refused, since compacting it saves little. `--force` compacts it anyway.

For staffers, the plugin also looks after compaction; it never compacts a staffer on its own, leaving that to Claude Code's automatic compaction:

- A `/compact` typed into a staffer waits one turn, in which the staffer updates its open items and, if it has one, its state file. The plugin compacts it as soon as that turn ends, with the instructions the `/compact` gave. Typing `/compact` again during that turn compacts at once.
- A `/compact` under 100K tokens is refused once. Typing it again within two minutes compacts anyway.
- Automatic compaction is never held. Instead, at 90% of the point where Claude Code compacts on its own, the staffer gets a note to update its records.

## The staff

`clost staff list` shows the staff on every machine, with the machine each staffer lives on, or `gone` for a staffer whose conversation Claude Code has deleted.

- `--scope device,folder` filters by scope.
- `--resident`, `--non-resident`, and `--visitors` (staffers from another machine with a folder here) filter by machine, and combine with each other.
- `--tree` shows who manages whom on this machine; a staffer from another machine with a folder here is placed at the top, with where it lives and whom it answers to.

**Hiring.** `staff hire SESSION` puts a session on the staff. Its name defaults to the session's title and its folder to where the session is filed, and `--description` is required. A session cannot hire itself.

**Dismissing.** `staff dismiss STAFFER` takes a staffer off the staff without touching its session, and keeps its staff file and any scope it holds, so hiring it again restores both. claudestra refuses to dismiss a staffer that is running in its tmux or that starts at login on any machine. Dismiss a staffer before trashing its session.

**Describing.** `staff describe STAFFER TEXT` changes what a staffer works on. A staffer can describe itself.

**Rotating.** `staff rotate STAFFER --reason "..." --prompt "..."` logs a rotation in a stopped staffer's staff file, and its next `session start`, `restart` or `autostart` carries it out: a new session takes its place, keeping its name, description, folders, scope, autostart, and open items, and the old session goes to the trash if it still has a transcript here, and is recorded in the staffer's history. Until then nothing else changes. Use it when a staffer's task is done and its records hold everything, when a session has grown large or old, or when its conversation is gone, as when Claude Code deletes a transcript idle past its `cleanupPeriodDays`. A running staffer is refused: stop it first, so that the brief is written once its work has stopped. `--model` gives the model the new session runs on and `--effort` how hard it thinks, and the pending rotation keeps both; a staffer that is only restarted keeps its own. Logging again replaces the pending rotation, and `--cancel` drops it; `staff list` marks a staffer with one pending, and `session show` gives its reason, who logged it, and when. The new session starts with only its staff file and its records, so the `--prompt` brief should say where the work stands. Rotating a staffer with a scope is reserved for you by default (`staff rotate (scoped staffer)`), and so is rotating a staffer tagged `no-trash`, since it trashes the old session. A specialist with autostart or tags of its own is rotated as any other, by its manager too, and its rotation carries its entries in `trust.yaml` over to the new session.

**Scope and autostart.** `staff scope STAFFER device|folder|none` gives a staffer a scope or clears it, and `staff autostart STAFFER on|off [--machine HOST]` sets whether a machine's login unit starts it. Left without a value, each offers a picker at a terminal that starts on the current value, and off a terminal shows the current value. `staff autostart` with no staffer at a terminal lists the machine's staffers with those that start at login ticked: space ticks, enter goes on, and what is ticked is what starts. Both are reserved for you unless you delegate them (design.md §4). `clost autostart` starts this machine's autostart staffers, as the login unit does at login; it is yours and the login unit's, and `permissions allow autostart device` lets a device scope run it too. A device scope starts those of them it may start, the command reports the rest as refused, and its own session, which is running, is left out.

**History.** `staff history list STAFFER` shows the sessions a staffer had before, along with its hires, dismissals, renames, and descriptions on this machine. `staff history add` records a session the staffer gave up some other way. An old session ID still reaches the staffer.

**Staffers from other machines.** `staff local-folder assign`, `remove`, and `list-missing` give a staffer that lives on another machine a folder on this one, take it away, or list the staffers with none. A folder here does not put it under anyone here: it answers to the managers and device scope of the machine it lives on, and this machine's device scope may only give it a folder here or take that away. `staff list` gives each staffer's `answers_to` on the machine it lives on, and `--tree` notes where a staffer from elsewhere lives and whom it answers to.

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

A session tagged `no-trash` can only be trashed by you. With several sessions, `trash add` trashes each one it may and reports the rest.

`trash purge` deletes the entries you name, each on its own, or every entry matching `--older-than DAYS`, `--moved` (copies left behind when `session send` or `session fetch` moved a session), `--moved-to HOST`, or `--rotated` (a staffer's old sessions, trashed when it was rotated); the filters combine. With none of these, it lets you tick entries from a list. A bulk purge skips entries tagged `no-purge`; name one to delete it. Purging is yours; you may let a device scope purge only moved copies (`trash purge (moved copies)`) or only a staffer's old sessions (`trash purge (rotated sessions)`), each a purge whose every entry is of that kind.

## Other machines

`clost machine list` shows the machines in `trust.yaml`, and `machine add` and `machine remove` (you only) describe a machine there or take it out. Run `machine add` on a machine to describe it, since its home and derived ID are worked out there; to describe another machine, give the `--home` and `--machine-id` that `machine add` printed there.

`clost session send SESSION HOST` and `session fetch SESSION HOST` (you only) move a stopped session to or from another machine over SSH. Only a machine with an `ssh` address in `trust.yaml` accepts connections, so run the transfer from the other machine. The destination folder comes from the staffer's staff file for that machine, or from `--to`, which the staff file then records. `send` asks you to type the session's full ID. A session tagged `machine-bound` or `folder-bound` never leaves its machine. `--copy-memory` copies the project's auto-memory too.

## Permissions

`clost permissions list` shows who may take each action. `permissions allow ACTION WHO` and `permissions deny ACTION WHO` change one action's rule for one relation or kind, and `permissions reset [ACTION [WHO]]` puts rules back to their defaults. An action is named as its command is typed, and a case of a command that has a rule of its own as the command with the case after it in brackets, such as `staff rotate (scoped staffer)`; `permissions list` shows each case under its command, and `allow`, `deny` and `reset` name one with `--case`: `permissions allow "trash purge" --case "rotated sessions" device`. At a terminal, a command with cases asks which, when `--case` is left out. Only you can change them, and only as far as design.md §4 allows. At a terminal, leave out the action or the relation to pick it, or run `permissions edit` to change every rule in one table: each change there is one that `allow`, `deny` or `reset` makes, and they are made together once the table is applied.

## Tags

Tags limit what can be done to particular sessions; design.md §5 lists them and what each refuses. Tag a folder to cover every session in it, or tag a single session.

- `clost tags` at a terminal lists folders and sessions to pick from, then the four tags with the current ones ticked; what you leave ticked is what it gets. `clost tags TARGET` goes straight to the tags.
- `clost tags TARGET --set TAGS` gives a folder or a session exactly those tags, comma-separated, and `--set ""` takes them all off.
- `clost tags TARGETS... --add TAGS` and `--remove TAGS` change several at once, each on its own.
- A target with a `/`, or starting with `~` or `.`, is a folder, and anything else is a session; `--folder` or `--session` says which. `--machine HOST` names a folder on another machine, as a path there.
- Off a terminal, or with `--json`, `clost tags` lists every tagged folder, on every machine, and every tagged session.

`clost session list` shows each session's tags, including the ones it inherits from its folders.

## Updating the config

Each config file records the version of its layout: `trust.yaml`, the staff files, `preferences.yaml` and the open-items files. When an update to claudestra changes a layout, the first command you run at a terminal shows what a migration would change and asks whether to do it now. You can also run `clost config migrate` yourself. It also rewrites, in claudestra's layout, any staff file claudestra did not write, such as one written by hand or by an early claudestra; the comments in such a file are dropped, and the plan says which files have them. Until a file is migrated, claudestra reads it as it is but refuses to change it, and an older claudestra on another machine refuses a newer file and asks you to update it.

With more than one machine, update claudestra on every machine before you migrate. Each machine leaves a record in the config folder of which layouts it reads, and `config migrate` refuses while another machine's record says it could not read the result, or no record has arrived from it: update claudestra there, run any command there, and let the folder sync.

## Preferences

`clost preferences list` shows your preferences, and `clost preferences set KEY VALUE` (you only) sets one. Sessions follow them, and ask you about any that are not set.

| Preference | Values |
| :--- | :--- |
| `finished-transcripts` | Once a session's work has gone out, `keep` its conversation, treat it as `disposable`, or `ask`. Unset means `ask`. |
| `fan-out-model` | When a session runs many subagents, use the `same` model, a `cheaper` one for a heavy fan-out after showing the projected cost, or `ask`. Unset means `ask`. |
| `device-scopes-machine-bound` | `yes` (the default): a device scope is never moved to another machine or given a folder on one. `no`: allowed, with a warning. |
| `update-reminders` | `yes` (the default) or `no`: a reminder at your terminal, at most once a day, when a newer release is out. |
| `when-away` | While you are away, a session that meets a decision only you can make either stops and waits (`wait`), or holds only what depends on you, writes the decision down where you will look, and carries on with the rest (`continue`). Unset means sessions ask. |
| `state-files` | Who keeps a state file besides the open items, in what form, where, and how each is named, in the user's own words. Unset means no one: a manager's open items are its record. |
| `compact-when` | `when-asked` (the default): a running staffer is compacted at its stop only with `session stop --compact`. `every-stop`: every stop compacts it, after its records turn. |
| `rotate-when` | When a manager gives a staffer a new session rather than resuming its old one: `task-done` (once its task is done and its records hold everything a successor needs, and before it is brought back after a long time inactive), `when-told` (only when you say so), or `ask`. claudestra never rotates on its own: a manager stops the staffer, then runs `staff rotate`. Unset means sessions ask. |
| `lifecycle` | Anything else about when staffers are stopped, compacted or rotated, in your own words. |

## Installing and removing

`clost setup` (you only, at a terminal) walks through every step not yet done, showing each plan and asking first (`--yes` takes every step, `--dry-run` shows them): this machine in `trust.yaml`, the guard, Remote Control, a device-scope manager that starts at login, the login unit, shell completion, and your preferences. Run it again at any time; it skips what is done.

`clost install guard | remote-control | login-unit | completion` installs one part at a time:

- `guard` adds the deny rules and hook that keep sessions out of claudestra's config folder. `--managed` prints a managed-settings drop-in to install as root instead.
- `remote-control` turns Remote Control on in your Claude Code settings.
- `login-unit` installs the systemd user unit that runs `clost autostart` at login, and enables it: a unit that is written and current but not enabled is enabled. Reinstall it if `claudestra` or `claude` moves.
- `completion` installs completion for `claudestra` and `clost` in zsh, bash, or fish. `--print` prints the script instead, for a shell you set up by hand.

The plugin installs the guard and completion whenever a session starts.

`clost uninstall` (you only) takes out the guard, shell completion, and the login unit, and keeps your config folder. After that, disable the plugin, or the next session puts the guard back, and run `uv tool uninstall claudestra`.

## Configuration

claudestra keeps everything in `$XDG_CONFIG_HOME/claudestra/` (normally `~/.config/claudestra/`): `trust.yaml`, the staff files in `staff.d/`, the open items in `open-items.d/`, `preferences.yaml`, and the guard. Paths that differ between machines are recorded for each machine, so the folder can be the same on all of them. **With more than one machine, sync the folder between them**, for example with Syncthing: who may act on which session, each manager's open items, and migrations all rely on every machine seeing the same config. Each machine writes its own files in it (its record in `machines.d/`, the open items of the managers living on it), so syncing never has two machines writing one file. `clost doctor` warns when another machine in `trust.yaml` has left no record there, which usually means the folder is not synced. Change it only through claudestra's commands; the guard refuses a session's tool calls into it.
