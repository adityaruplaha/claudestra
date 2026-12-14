# claudestra plugin

claudestra runs Claude Code sessions as a machine's long-lived staff, with a chain of command: it keeps track of every session, starts and stops sessions in tmux, lets sessions manage other sessions within limits the user sets, and removes sessions to a trash rather than deleting them. This plugin checks that the claudestra CLI is installed, keeps its guard in place, and ships the skills that teach sessions to use it. The CLI and its documentation are in the [repository](https://github.com/adityaruplaha/claudestra).

Linux only; it needs [uv](https://docs.astral.sh/uv/) and tmux.

Install it in Claude Code with:

```
/plugin install claudestra --marketplace adityaruplaha/claudestra
```

## What it does when a session starts

Each time a session starts, the plugin does the following in the background; the session does not wait for it.

1. **Checks for the claudestra CLI** at the version this plugin pins. The version is fixed in the plugin, so an update to the plugin is the only thing that changes it. If that version is not installed, the plugin installs nothing by default: it shows a notice with the command that installs it, `uv tool install --force git+https://github.com/adityaruplaha/claudestra@v<version>`, and does none of the steps below until it is installed. A session asked about claudestra offers to run the command, and asks before it does.

   With the **`auto_install`** option on (off by default; set it in `/config`), the plugin runs that command itself instead. The `source` option installs from somewhere else, such as a fork or a local checkout, which is installed editable; the notice then gives that command.

   Steps 2 to 4 run only once the pinned claudestra is installed.
2. **Puts claudestra's guard in place** by running `claudestra install guard`. The guard **changes the user's own Claude Code settings**, `~/.claude/settings.json`:
   - it adds `permissions.deny` rules that keep the `Read` and `Edit` tools, and the shell's common file commands, out of claudestra's config folder, `~/.config/claudestra/`;
   - it adds a `PreToolUse` hook, a script it writes into that folder, which refuses any tool call that names the folder and any edit of the settings that would take the hook out;
   - if the sandbox is on, it adds the folder to `sandbox.filesystem.denyRead` and `denyWrite`, and claudestra's commands to `sandbox.excludedCommands`.

   It only adds to the settings and keeps everything else in them. Because the guard lives in the user's settings, it stays in force while the plugin is disabled, and the plugin puts it back at every session's start if it has been removed.
3. **Installs shell completion** for `claudestra` and `clost` in zsh, bash or fish: a script under `~/.local/share/claudestra/` with one marked line in `~/.zshrc` or `~/.bashrc` that loads it, or a file in fish's completions folder.
4. **Reminds the user to run `claudestra setup`**, with a notice, until they have chosen their preferences.

## Tools

The plugin offers every claudestra command a session may run as a tool, each running the CLI and named after the command, such as `session_stop` or `staff_rotate` (`show` and `summary` are `session show` and `session summary`, and `permissions` is `permissions list`). Each tool takes the command's own arguments and options, from the description of its commands that claudestra writes into the plugin, and one that changes something takes `dry_run`, which shows its plan and changes nothing. They appear as `mcp__claudestra__<name>`, so permission rules can allow or deny each one; claudestra applies its own rules to every call, as it does on the command line. The ten sessions use most (`whoami`, `show`, `summary`, `session_list`, `staff_list`, `open_items_list`, `permissions`, and adding, updating and deleting open items) are in every session's tool list; the rest wait behind Claude Code's tool search, so a session that never uses claudestra pays little for them. What is the user's alone, such as purging the trash or setting preferences, and what needs a terminal, such as `session attach` and `setup`, stays on the command line.

## Compaction

For a session on claudestra's staff, the plugin also looks after compaction, so that the staffer's records are current when its conversation is compacted:

- a `/compact` typed into it waits for one turn, in which the staffer brings its open items, and its state file if it has one, up to date; the plugin then compacts it;
- a `/compact` under 100K tokens is refused once, since compacting that early saves little; typing it again goes ahead;
- an automatic compaction is never held, but near its point the staffer is told to bring its records up to date.

The plugin never compacts a staffer on its own; Claude Code's automatic compaction keeps a busy staffer's context in bounds.

`claudestra session compact` reaches a running session through the plugin, using files in claudestra's state folder, `~/.local/state/claudestra/compact/`. Each file names the protocol it is written in, and a plugin and a claudestra of different protocols do not take each other's: the session is then compacted by typing `/compact` into it, and stopped without its records turn, which the stop says.

claudestra reads Claude Code's own files on your machine, the session transcripts among them, to list, summarise, move and audit sessions; it reads them only there and only when one of its commands is run. The plugin sends nothing anywhere. Its only network access is uv fetching the pinned release from GitHub, with `auto_install` on.

## Undoing it

1. Run `claudestra uninstall` in a terminal. It takes out the guard, shell completion and the login unit, if `claudestra setup` installed one. It keeps claudestra's config folder.
2. Disable or uninstall the plugin, or the next session puts the guard back.
3. Run `uv tool uninstall claudestra`.

## Example prompts

- "Which sessions are running on this machine, and which of them are on the staff?"
- "Start the staffer that manages ~/Projects/website and brief it to fix the broken links on the home page, then tell me when it reports back."
- "Is session 3f2a91c0 finished? If its work has gone out, move it to the trash."
