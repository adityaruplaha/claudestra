# claudestra: orchestrating Claude Code sessions

claudestra, from Claude and orchestra, runs long-lived Claude Code sessions as a machine's **staff**, on one machine or several, with a chain of command. It keeps track of every session, starts and stops sessions in a tmux session of its own with Remote Control on, lets sessions manage other sessions within limits you set, moves sessions between folders and between machines, finds forks, orphans and stale state, and removes sessions to a trash rather than deleting them.

The command is `claudestra`, also installed as `clost`. How it is built, and why, is in [DESIGN.md](DESIGN.md).

## Requirements

- Linux, with tmux and [uv](https://docs.astral.sh/uv/).
- Claude Code, with **Remote Control on for every session**. Sessions coordinate by messaging each other, and a session without Remote Control cannot be addressed. `claudestra setup` turns it on.
- systemd, if staffers are to start at login.

## Installing

claudestra ships as a Claude Code plugin. This repository is its own marketplace:

```
/plugin install claudestra --marketplace adityaruplaha/claudestra
```

On Claude Code older than 2.1.275, add the marketplace first, with `/plugin marketplace add adityaruplaha/claudestra`, then `/plugin install claudestra@claudestra`.

When a session starts, the plugin checks that the claudestra version it pins is installed, puts claudestra's guard in place (deny rules and a hook that keep sessions out of its config), and installs shell completion. If that version is not installed, the plugin installs nothing by default: it shows the command that installs it, which a session offers to run for you. Turn on its `auto_install` option in `/config` to have it run the command itself. To install the CLI yourself, with or without the plugin:

```
uv tool install git+https://github.com/adityaruplaha/claudestra@v0.4.0
```

Then, in a terminal:

```
clost setup
```

`setup` walks through each step not yet done, showing what it will do and asking first: this machine in `trust.yaml`, the guard, Remote Control, a device-scope manager that starts at login, the login unit, shell completion, and your preferences. Run it again at any time; it skips what is done.

## The staff

- A **session** is any Claude Code session.
- A **staffer** is a session on the staff: it has a staff file giving its name, the folder it works in on each machine, and what it works on.
- A **manager** is a staffer with **folder scope**: it runs the staffers whose folders lie inside its own.
- A **device scope** is a machine's top manager, under you: it organises the machine's sessions and runs what no folder manager holds.
- A **specialist** is a staffer with no scope.

You alone decide who is on the staff with what scope (`clost trust`). claudestra works out who is calling from the process chain, never from an argument, so a session cannot claim to be someone else, and when any Claude process is in the chain it refuses whatever is yours alone. `clost whoami` says who claudestra takes you to be, and `clost permissions` who may do what. Who may do what is yours to change, within limits: `clost trust permissions allow | deny | reset` keeps what differs from the defaults in `trust.yaml`.

## Commands

Every argument that names a session, staffer, trash entry, machine, folder or choice can be given on the command line, or left out at a terminal and picked from a list. Without a terminal, as when a session runs claudestra, it must be given. Every changing command prints its plan first; `--dry-run` (`-n`) stops there, and `--yes` (`-y`) skips the question. A bare group shows its help. Bare `clost` at a terminal opens a menu of every command.

**Reading**

| Command                   |                                                                                                             |
| :------------------------ | :---------------------------------------------------------------------------------------------------------- |
| `clost show SESSION`    | One session in full.                                                                                        |
| `clost summary SESSION` | Whether a session is finished: the prompts you typed, what other sessions relayed, its last reply.          |
| `clost whoami`          | Who claudestra takes you to be, your scope, and who manages you.                                            |
| `clost permissions`     | Who may take each action.                                                                                   |
| `clost doctor`          | Checks every fact about Claude Code's files that claudestra relies on, and its own setup. Its `versions` warning, "unchecked versions", is expected after a Claude Code update and usually harmless. |
| `clost audit`           | What needs attention: forks, subagent copies, links, orphans, stale state, staffers whose conversation is gone. `--fix` fixes what is safe to. |
| `clost check`           | `trust.yaml` and the staff files against this machine.                                                    |
| `clost log [SESSION]`   | What claudestra has done here: who did what to which session, and when.                                     |

Every reading command takes `--json`.

**Running and organising sessions**: `clost session …`

| Command                          |                                                                                                                                |
| :------------------------------- | :----------------------------------------------------------------------------------------------------------------------------- |
| `list`                         | Every session on this machine, staffers first. Also `ls`.                                                                      |
| `start`, `stop`, `restart` | Run sessions in claudestra's tmux session.                                                                                     |
| `type SESSION TEXT`            | Type a line into a running session and press Enter.                                                                            |
| `peek SESSION`                 | The end of a running session's screen, without attaching.                                                                      |
| `wait SESSIONS`                | Wait until sessions are idle or stopped.                                                                                       |
| `attach [SESSION]`             | Open claudestra's tmux at one session's window, or the whole of it (you only). Ctrl-b d detaches.                              |
| `compact SESSION`              | Compact a session: a running one through the plugin, or by typing `/compact`; a stopped one by starting it, which is discouraged. |
| `spawn FOLDER`                 | Begin a new session in a folder, with `--prompt`, `--name`, and `--staff` to hire it. A session's spawn is always hired. |
| `rename SESSION NAME`          | Rename a session as `/rename` does.                                                                                          |
| `move SESSION FOLDER`          | Refile a stopped session under another folder, as if it had always run there.                                                  |

`move`, `machine send` and `machine fetch` take `--copy-memory` to copy the project's auto-memory too, adding only what the destination lacks.

`clost autostart` starts this machine's autostart staffers; the login unit runs it at login.

**The staff**: `clost staff list | hire | dismiss | rotate | history | describe | local-folder`. `staff list` (also `ls`) shows the staff on every machine and the machine each lives on, or `gone` for one whose conversation Claude Code has deleted; `--scope device,folder` narrows it by scope, `--resident`, `--non-resident` and `--visitors` (staffers from another machine with a folder here) by machine, and `--tree` shows who manages whom on this machine. `staff local-folder assign | remove | list-missing` gives a staffer that lives on another machine a folder on this one, takes it away, or lists those with none. `staff rotate` gives a staffer a new session and keeps its name, description, folders, scope and autostart, with `--prompt` for its brief and `--reason` for its history; an old session that still has a transcript goes to the trash. `staff history list` shows the sessions a staffer had before and its hires and dismissals on this machine, and `staff history add` records a session given up some other way.

**Open items**: `clost open-items list | get | search | add | update | delete | reassign`. Each manager keeps the open items of its project, its own and its specialists', as a title, a short description, a state, what it waits on, who holds it and where the project tracks it. `list` shows the caller's project, or a staffer's, or `--all`; `--waiting-on user` shows what waits on you. A manager adds and deletes its own items; a specialist reports to its manager, which deletes the item once it has checked the work is done.

**The trash**: `clost trash list | add | restore | purge`. Claude Code has no per-session delete; claudestra moves a session and every store keyed by it to a trash, puts it back exactly with `restore`, and only `purge` deletes: the entries named, or every one passing `--older-than DAYS`, `--moved` (the copies a `machine send` or `fetch` left behind when the session moved) or `--moved-to HOST`, or, with none of these, the ones ticked from the trash.

**Other machines**: `clost machine list | send | fetch` move a stopped session between machines (you only).

**Installing parts one at a time**: `clost install guard | remote-control | login-unit | completion`

**Trust**: `clost trust show | grant | revoke | autostart | protect | machine | permissions` (changes are yours, unless you delegate some of them to a device scope with `trust permissions`)

**Preferences**: `clost preferences` shows them; `clost preferences KEY [VALUE]` sets one (you only). Sessions follow them:

| Preference               |                                                                                                            |
| :----------------------- | :--------------------------------------------------------------------------------------------------------- |
| `finished-transcripts` | Once a session's work has gone out: `keep` its conversation, treat it as `disposable`, or `ask`.     |
| `fan-out-model`        | When a session runs many subagents: the `same` model, a `cheaper` one for a heavy fan-out, or `ask`. |
| `device-scopes-machine-bound` | `yes` (the default): a device scope is never moved to another machine or given a folder on one. `no`: allowed, with a warning. |
| `update-reminders`     | `yes` (the default) or `no`: a reminder at your terminal when a newer release is out.                  |

`clost help` is `-h`, and `clost version` is `-v`.

**Removing it**: `clost uninstall` takes out the guard, shell completion and the login unit; then disable the plugin and run `uv tool uninstall claudestra`. Your config folder is kept.

## Shell completion

`clost install completion` installs completion for `claudestra` and `clost` in zsh, bash or fish; the plugin does this for you. `clost install completion --print` prints the script for a shell set up by hand.

## Configuration

Everything claudestra keeps is in `$XDG_CONFIG_HOME/claudestra/` (`~/.config/claudestra/`): `trust.yaml`, the staff files in `staff.d/`, `preferences.yaml`, and the guard. Where a path differs between machines, it is given for each machine, so the folder can be kept in step between them, for example with Syncthing. Change it only through claudestra's commands; the guard refuses a session's tool call into it.

## Developing

```
uv sync
uv run pytest
uv run ruff check
uv run ruff format
claude plugin test plugin
```

Install a checkout with `uv tool install --editable .`; an editable install is never reminded of updates. Tests never touch real sessions: they use fixture homes, a fake `/proc`, their own tmux server and a stand-in for `claude`. CI runs all five on every push and pull request.

## Releasing

There is no changelog; the commit history is the record. To release, set the version in `pyproject.toml`, `plugin/.claude-plugin/plugin.json` and `VERSION` in `plugin/hooks/register.ts`, commit, and push a tag `v<version>`. The release workflow checks that all three name the tag's version, runs CI, and creates a GitHub release with generated notes.

## Privacy and security

claudestra collects nothing and sends nothing anywhere; what it reaches the network for, and how to turn each off, is in [PRIVACY.md](PRIVACY.md). Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Licence

Apache License 2.0: see [LICENSE](LICENSE). Redistributions carry the [NOTICE](NOTICE) file.
