// claudestra's version (pyproject.toml) and its command line as it describes itself
// (src/claudestra/cli/describe.py): every command, with its arguments and options in the order the command line
// takes them. Written by `uv run python plugin/generate.py` and never by hand; a test fails when it is not what that writes.

export type Parameter = {
  name: string
  kind: 'argument' | 'option'
  type: 'string' | 'integer' | 'number' | 'boolean'
  many: boolean // an argument given any number of times, or an option that may be repeated
  required: boolean
  help: string
  flags?: string[] // an option's, the first being the one to pass
  choices?: string[]
}

export type Command = {
  path: string[] // the words that run it
  help: string
  json: boolean // whether it has a JSON form, under --json
  parameters: Parameter[]
}

// The claudestra these commands are, which the plugin pins.
export const VERSION = '0.7.1'

// The flags every command takes after its name: for JSON, for no question asked, and for a dry run.
export const GLOBAL: { json: string[]; yes: string[]; dry: string[] } = {"json": ["--json"], "yes": ["--yes", "-y"], "dry": ["--dry-run", "-n"]}

export const COMMANDS: Command[] = [
  {"path": ["help"], "help": "Show this help, as -h does.", "json": false, "parameters": [] },
  {"path": ["version"], "help": "Print claudestra's version, as -v does.", "json": false, "parameters": [] },
  {"path": ["whoami"], "help": "The caller, as the process chain shows it, whether it runs under Claude, and what it may do.", "json": true, "parameters": [
      {"name": "chain", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Also print the process chain claudestra judged the caller by.", "flags": ["--chain"]},
    ] },
  {"path": ["audit"], "help": "What needs attention: forks, subagent copies, links, redirects, orphans, stale state. Read-only but for --fix, whose result is the fix's.", "json": true, "parameters": [
      {"name": "reports", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Reports to run: names, staff, open-items, two-homes, runs, forks, subagents, links, redirects, orphans, stale, jobs, slugs, config. Default: all."},
      {"name": "fix", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Fix the trivial drift found: staffers' staff file names following their sessions' titles, and project folders that hold nothing removed.", "flags": ["--fix"]},
    ] },
  {"path": ["doctor"], "help": "Check on this machine every fact about Claude Code's files that claudestra relies on (docs/architecture.md §3).", "json": true, "parameters": [
      {"name": "names", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Checks to run: machine, login-unit, guard, remote-control, config-sync, versions, pid-files, proc-start, slug-rule, transcript-ids, record-types, env-session-id, bridge-ids, subagents, jobs, claude-agents. Default: all."},
      {"name": "deep", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Read every record of every transcript, not only heads and tails.", "flags": ["--deep"]},
    ] },
  {"path": ["log"], "help": "What claudestra has done on this machine: who did what to which session, and when.", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "Only what was done to this session."},
      {"name": "last", "kind": "option", "type": "string", "many": false, "required": false, "help": "How many entries to show, newest last.", "flags": ["--last"]},
    ] },
  {"path": ["autostart"], "help": "Start this machine's autostart staffers, as trust.yaml lists them; the login unit runs this at login. The user's and the login unit's, and a device scope's where the user allows it, which starts those of them it may.", "json": true, "parameters": [
      {"name": "claude", "kind": "option", "type": "string", "many": false, "required": false, "help": "The claude to run, by exact path (the login unit records it); the user's or the login unit's only.", "flags": ["--claude"]},
    ] },
  {"path": ["tags"], "help": "The tags on folders and sessions: list them, or change one target's at a terminal, or change them with --add, --remove or --set.", "json": true, "parameters": [
      {"name": "targets", "kind": "argument", "type": "string", "many": true, "required": false, "help": "A folder (with a /, or starting ~ or .) or a session; picked at a terminal."},
      {"name": "add", "kind": "option", "type": "string", "many": false, "required": false, "help": "Tags, comma-separated: machine-bound, folder-bound, no-trash, no-purge.", "flags": ["--add"]},
      {"name": "remove", "kind": "option", "type": "string", "many": false, "required": false, "help": "Tags, comma-separated: machine-bound, folder-bound, no-trash, no-purge.", "flags": ["--remove"]},
      {"name": "set_", "kind": "option", "type": "string", "many": false, "required": false, "help": "Exactly these tags, comma-separated; empty for none.", "flags": ["--set"]},
      {"name": "folder", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Read each target as a folder.", "flags": ["--folder"]},
      {"name": "session", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Read each target as a session.", "flags": ["--session"]},
      {"name": "machine", "kind": "option", "type": "string", "many": false, "required": false, "help": "Folders on this machine, as trust.yaml names it, as paths there; default: this one.", "flags": ["--machine"]},
    ] },
  {"path": ["setup"], "help": "Set claudestra up on this machine, a step at a time, skipping what is done (the user, at a terminal).", "json": false, "parameters": [] },
  {"path": ["uninstall"], "help": "Take out the guard, shell completion and the login unit, so removing claudestra leaves nothing broken (the user only).", "json": true, "parameters": [] },
  {"path": ["session", "list"], "help": "Every session on this machine, staffers first, then running ones.", "json": true, "parameters": [] },
  {"path": ["session", "show"], "help": "One session in full.", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
    ] },
  {"path": ["session", "summary"], "help": "Is a session finished? Its typed prompts, what was relayed, and its last reply.", "json": true, "parameters": [
      {"name": "sessions", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Sessions, as for one; picked at a terminal."},
      {"name": "reply_chars", "kind": "option", "type": "string", "many": false, "required": false, "help": "How much of the last reply to show.", "flags": ["--reply-chars"]},
    ] },
  {"path": ["session", "start"], "help": "Start sessions in claudestra's tmux session: staffers by name, any other session (the user only) by ID.", "json": true, "parameters": [
      {"name": "sessions", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Staffers' names, or any session's ID; picked at a terminal."},
      {"name": "claude", "kind": "option", "type": "string", "many": false, "required": false, "help": "The claude to run, by exact path (the login unit records it); the user's or the login unit's only.", "flags": ["--claude"]},
      {"name": "effort", "kind": "option", "type": "string", "many": false, "required": false, "help": "How hard it thinks from this start on, as claude --effort takes it; default: as it was.", "flags": ["--effort"], "choices": ["low", "medium", "high", "xhigh", "max"]},
    ] },
  {"path": ["session", "stop"], "help": "Stop sessions running in claudestra's tmux; their conversations are kept. A running staffer first brings its records up to date in a turn of its own; with --compact, or the user's `compact-when` set to `every-stop`, it is compacted after that turn.", "json": true, "parameters": [
      {"name": "sessions", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Running sessions, by name or ID; picked at a terminal."},
      {"name": "force", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Stop a session at once, even in the middle of a turn, with no records turn first.", "flags": ["--force"]},
      {"name": "compact", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Compact a running staffer after its records turn, before it stops.", "flags": ["--compact"]},
      {"name": "timeout", "kind": "option", "type": "number", "many": false, "required": false, "help": "Seconds to wait for a records turn or a compaction.", "flags": ["--timeout"]},
    ] },
  {"path": ["session", "restart"], "help": "Stop, then start; the stop is `session stop`'s, records turn included. With --outdated, every running staffer on an older Claude Code than the one a start would run is restarted too, except one written within --recent-minutes, which may be in use.", "json": true, "parameters": [
      {"name": "sessions", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Sessions, by name or ID; picked at a terminal."},
      {"name": "claude", "kind": "option", "type": "string", "many": false, "required": false, "help": "The claude to run, by exact path (the login unit records it); the user's or the login unit's only.", "flags": ["--claude"]},
      {"name": "force", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Stop a session at once, even in the middle of a turn, with no records turn first.", "flags": ["--force"]},
      {"name": "compact", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Compact a running staffer after its records turn, before it stops.", "flags": ["--compact"]},
      {"name": "timeout", "kind": "option", "type": "number", "many": false, "required": false, "help": "Seconds to wait for a records turn or a compaction.", "flags": ["--timeout"]},
      {"name": "outdated", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Also every running staffer on a Claude Code older than the one a start would run.", "flags": ["--outdated"]},
      {"name": "recent_minutes", "kind": "option", "type": "number", "many": false, "required": false, "help": "With --outdated, leave alone a staffer it found whose session was written this recently.", "flags": ["--recent-minutes"]},
      {"name": "effort", "kind": "option", "type": "string", "many": false, "required": false, "help": "How hard it thinks from this start on, as claude --effort takes it; default: as it was.", "flags": ["--effort"], "choices": ["low", "medium", "high", "xhigh", "max"]},
    ] },
  {"path": ["session", "type"], "help": "Type a line into a session running in claudestra's tmux and press Enter (the user's, a device scope's, or its manager's).", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "text", "kind": "argument", "type": "string", "many": false, "required": false, "help": "One line to type; Enter is pressed after it."},
    ] },
  {"path": ["session", "peek"], "help": "Show the screen of a session running in claudestra's tmux, without attaching (anyone).", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "lines", "kind": "option", "type": "string", "many": false, "required": false, "help": "How many lines of its screen to show.", "flags": ["--lines", "-l"]},
    ] },
  {"path": ["session", "wait"], "help": "Wait until sessions are idle, or have stopped; exits 1 if any is still busy at the timeout (anyone).", "json": true, "parameters": [
      {"name": "sessions", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Running sessions, by name or ID; picked at a terminal."},
      {"name": "timeout", "kind": "option", "type": "number", "many": false, "required": false, "help": "Seconds to wait before giving up.", "flags": ["--timeout", "-t"]},
    ] },
  {"path": ["session", "attach"], "help": "Attach to claudestra's tmux session, at one session's window (the user only). Ctrl-b d detaches.", "json": false, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The session whose window to open, or `all` for the whole tmux session; picked at a terminal."},
    ] },
  {"path": ["session", "compact"], "help": "Compact a session. A running one is asked through claudestra's plugin, which has it bring its records up to date first, or has /compact typed into it; a stopped one is resumed in claudestra's tmux to compact and stopped again, which the plan warns against.", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "instructions", "kind": "argument", "type": "string", "many": false, "required": false, "help": "What the summary should keep, as /compact takes it."},
      {"name": "timeout", "kind": "option", "type": "number", "many": false, "required": false, "help": "Seconds to wait for the compaction.", "flags": ["--timeout"]},
      {"name": "claude", "kind": "option", "type": "string", "many": false, "required": false, "help": "The claude to run, by exact path (the login unit records it); the user's or the login unit's only.", "flags": ["--claude"]},
      {"name": "force", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Compact a running session however little its context holds.", "flags": ["--force"]},
    ] },
  {"path": ["session", "spawn"], "help": "Begin a new session in a folder, in claudestra's tmux (the user's, anywhere; a device scope's, anywhere on its machine; a manager's, inside its folder).", "json": true, "parameters": [
      {"name": "folder", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The folder it works in; asked for at a terminal."},
      {"name": "prompt", "kind": "option", "type": "string", "many": false, "required": false, "help": "Its first prompt: the brief.", "flags": ["--prompt"]},
      {"name": "name", "kind": "option", "type": "string", "many": false, "required": false, "help": "Its name, shown and used to reach it.", "flags": ["--name"]},
      {"name": "staff", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Hire it into the folder, as a specialist.", "flags": ["--staff"]},
      {"name": "description", "kind": "option", "type": "string", "many": false, "required": false, "help": "What it works on, with --staff.", "flags": ["--description"]},
      {"name": "model", "kind": "option", "type": "string", "many": false, "required": false, "help": "The model it runs on, as claude --model takes it; default: claude's.", "flags": ["--model"]},
      {"name": "effort", "kind": "option", "type": "string", "many": false, "required": false, "help": "How hard it thinks, as claude --effort takes it; default: claude's.", "flags": ["--effort"], "choices": ["low", "medium", "high", "xhigh", "max"]},
      {"name": "claude", "kind": "option", "type": "string", "many": false, "required": false, "help": "The claude to run, by exact path (the login unit records it); the user's or the login unit's only.", "flags": ["--claude"]},
    ] },
  {"path": ["session", "move"], "help": "Refile a stopped session under FOLDER on this machine, as if it had always run there.", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "folder", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The folder to refile it under; asked for at a terminal."},
      {"name": "src", "kind": "option", "type": "string", "many": false, "required": false, "help": "The folder the session is filed under, where its slug alone cannot tell.", "flags": ["--from"]},
      {"name": "exact", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Rewrite only the launch folder's cwd, leaving work in its subfolders as it was.", "flags": ["--exact"]},
      {"name": "copy_memory", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Also copy the project's auto-memory, adding what the destination lacks, overwriting nothing.", "flags": ["--copy-memory"]},
    ] },
  {"path": ["session", "rename"], "help": "Rename a session as /rename does inside one; one running in claudestra's tmux has /rename typed into it. A staffer's staff file follows.", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "name", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The new name."},
    ] },
  {"path": ["session", "send"], "help": "Move a stopped session from this machine to HOST. The user confirms by typing its ID (docs/architecture.md §6.3).", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "host", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The other machine, as trust.yaml names it; picked at a terminal."},
      {"name": "dest", "kind": "option", "type": "string", "many": false, "required": false, "help": "The folder on HOST; default: the staffer's staff file.", "flags": ["--to"]},
      {"name": "src", "kind": "option", "type": "string", "many": false, "required": false, "help": "The folder the session is filed under here.", "flags": ["--from"]},
      {"name": "copy_memory", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Also copy the project's auto-memory, adding what the destination lacks, overwriting nothing.", "flags": ["--copy-memory"]},
    ] },
  {"path": ["session", "fetch"], "help": "Move a stopped session from HOST to this machine: its full ID, or a staffer that works there (the user only).", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The session's full ID, or a staffer that works on HOST; picked at a terminal."},
      {"name": "host", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The other machine, as trust.yaml names it; picked at a terminal."},
      {"name": "src", "kind": "option", "type": "string", "many": false, "required": false, "help": "The folder on HOST the session is filed under; default: the staffer's staff file.", "flags": ["--from"]},
      {"name": "dest", "kind": "option", "type": "string", "many": false, "required": false, "help": "The folder here; default: the staffer's staff file.", "flags": ["--to"]},
      {"name": "copy_memory", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Also copy the project's auto-memory, adding what the destination lacks, overwriting nothing.", "flags": ["--copy-memory"]},
    ] },
  {"path": ["staff", "list"], "help": "The staff, on every machine: each staffer's name, session, scope, the machine it lives on and its folder; --tree for who manages whom here. The residency filters add to each other.", "json": true, "parameters": [
      {"name": "scope", "kind": "option", "type": "string", "many": false, "required": false, "help": "Only staffers with these scopes: device, folder, or both, comma-separated.", "flags": ["--scope"]},
      {"name": "resident", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Staffers whose session lives on this machine.", "flags": ["--resident"]},
      {"name": "non_resident", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Staffers whose session lives on another machine.", "flags": ["--non-resident"]},
      {"name": "visitors", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Staffers that live on another machine and have a folder on this one.", "flags": ["--visitors"]},
      {"name": "tree", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Who manages whom on this machine, as a tree.", "flags": ["--tree"]},
    ] },
  {"path": ["staff", "hire"], "help": "Put a session on the staff, or back on it after a dismissal (the user's; a manager's, into its folder; a device scope's, where no manager is).", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."},
      {"name": "name", "kind": "option", "type": "string", "many": false, "required": false, "help": "Its name on the staff; default: its title.", "flags": ["--name"]},
      {"name": "folder", "kind": "option", "type": "string", "many": false, "required": false, "help": "Where it works on this machine; default: where it is filed.", "flags": ["--folder"]},
      {"name": "description", "kind": "option", "type": "string", "many": false, "required": false, "help": "What it works on; asked for at a terminal if not given.", "flags": ["--description"]},
    ] },
  {"path": ["staff", "dismiss"], "help": "Take a staffer off the staff; its session and any scope are kept, and `claudestra staff hire` brings it back.", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
    ] },
  {"path": ["staff", "rotate"], "help": "Log a rotation for a stopped staffer, which its next `session start`, `restart` or `autostart` carries out: a new session takes its place, keeping its name, description, folders, scope and autostart, and the old session, if it has a transcript here, goes to the trash (as dismiss allows; one with a scope or autostart, the user's). A running staffer is refused; logging again replaces the rotation pending, and --cancel drops it.", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
      {"name": "prompt", "kind": "option", "type": "string", "many": false, "required": false, "help": "Its brief, after the opening written from its staff file; a session must give one.", "flags": ["--prompt"]},
      {"name": "recent_minutes", "kind": "option", "type": "number", "many": false, "required": false, "help": "Refuse a staffer whose session was written this recently.", "flags": ["--recent-minutes"]},
      {"name": "reason", "kind": "option", "type": "string", "many": false, "required": false, "help": "Why, for its history; asked for at a terminal if not given.", "flags": ["--reason"]},
      {"name": "cancel", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Drop the rotation pending for it.", "flags": ["--cancel"]},
      {"name": "model", "kind": "option", "type": "string", "many": false, "required": false, "help": "The model its new session runs on, as claude --model takes it; default: claude's.", "flags": ["--model"]},
      {"name": "effort", "kind": "option", "type": "string", "many": false, "required": false, "help": "How hard its new session thinks, as claude --effort takes it; default: claude's.", "flags": ["--effort"], "choices": ["low", "medium", "high", "xhigh", "max"]},
    ] },
  {"path": ["staff", "describe"], "help": "Change what a staffer works on, as its staff file says (whoever may hire it, and the staffer itself).", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
      {"name": "description", "kind": "argument", "type": "string", "many": false, "required": false, "help": "What it works on now; asked for at a terminal if not given."},
    ] },
  {"path": ["staff", "scope"], "help": "Give a staffer device or folder scope, or `none` to clear it (the user's; folder scope, on its own machine, a device scope's where the user allows it). With no scope given off a terminal, show the one it has.", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
      {"name": "value", "kind": "argument", "type": "string", "many": false, "required": false, "help": "device, folder or none; picked at a terminal, and left out off one, the scope it has."},
    ] },
  {"path": ["staff", "autostart"], "help": "Whether a machine's login unit starts a staffer (the user's; on its own machine, a device scope's where the user allows it). With no value given off a terminal, show whether it does; with no staffer at a terminal, tick the staffers that start at login.", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
      {"name": "value", "kind": "argument", "type": "string", "many": false, "required": false, "help": "on or off; picked at a terminal, and left out off one, what it is."},
      {"name": "machine", "kind": "option", "type": "string", "many": false, "required": false, "help": "The machine, as trust.yaml names it; default: this one.", "flags": ["--machine"]},
    ] },
  {"path": ["staff", "local-folder", "assign"], "help": "Give a staffer that lives on another machine a folder on this one, in its staff file.", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer whose session lives on another machine; picked at a terminal."},
      {"name": "folder", "kind": "argument", "type": "string", "many": false, "required": false, "help": "Its folder on this machine; asked for at a terminal."},
    ] },
  {"path": ["staff", "local-folder", "remove"], "help": "Take this machine's folder out of the staff file of a staffer that lives on another machine.", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer whose session lives on another machine and has a folder here; picked at a terminal."},
    ] },
  {"path": ["staff", "local-folder", "list-missing"], "help": "The staffers that live on another machine and have no folder on this one; device scopes are left out while they are bound to their own machines (`claudestra preferences list`).", "json": true, "parameters": [] },
  {"path": ["staff", "history", "list"], "help": "A staffer's history, oldest first: the sessions it had before, with when and why each was rotated, and its hires, dismissals, renames and descriptions on this machine (anyone).", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
    ] },
  {"path": ["staff", "history", "add"], "help": "Record a session a staffer had before, as rotate does (who may describe it, and the staffer itself).", "json": true, "parameters": [
      {"name": "staffer", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer's name or full ID, or anything that names its session here; picked at a terminal."},
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The full ID of the session it had before."},
      {"name": "at", "kind": "option", "type": "string", "many": false, "required": false, "help": "When it was given up, as an ISO time with its UTC offset; default now.", "flags": ["--at"]},
      {"name": "reason", "kind": "option", "type": "string", "many": false, "required": false, "help": "Why; asked for at a terminal if not given.", "flags": ["--reason"]},
    ] },
  {"path": ["open-items", "list"], "help": "The open items of a project: a manager's own, or those a specialist holds; with none, the caller's; --all for every manager's.", "json": true, "parameters": [
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer: a manager's items, or those a specialist holds; picked at a terminal, with all."},
      {"name": "everything", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Every manager's open items, on every machine.", "flags": ["--all"]},
      {"name": "waiting_on", "kind": "option", "type": "string", "many": false, "required": false, "help": "user, upstream, a staffer's name, or none.", "flags": ["--waiting-on"]},
    ] },
  {"path": ["open-items", "search"], "help": "The open items in a project whose title, description or where holds the text; --all for every manager's.", "json": true, "parameters": [
      {"name": "text", "kind": "argument", "type": "string", "many": false, "required": true, "help": "Text in the title, description or where, in any case."},
      {"name": "session", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A staffer: a manager's items, or those a specialist holds; picked at a terminal, with all."},
      {"name": "everything", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Every manager's open items, on every machine.", "flags": ["--all"]},
    ] },
  {"path": ["open-items", "get"], "help": "One open item in full: its manager, when it was made, and every field.", "json": true, "parameters": [
      {"name": "item", "kind": "argument", "type": "string", "many": false, "required": false, "help": "An open item's ULID, or the last 6 or more characters of it; picked at a terminal."},
    ] },
  {"path": ["open-items", "add"], "help": "Add an open item to a manager's project (the manager's own, or the user's).", "json": true, "parameters": [
      {"name": "title", "kind": "argument", "type": "string", "many": false, "required": false, "help": "What is open, in a line; asked for at a terminal."},
      {"name": "manager", "kind": "option", "type": "string", "many": false, "required": false, "help": "The manager whose project it is; the caller, for a manager.", "flags": ["--manager"]},
      {"name": "description", "kind": "option", "type": "string", "many": false, "required": false, "help": "A short description.", "flags": ["--description"]},
      {"name": "state", "kind": "option", "type": "string", "many": false, "required": false, "help": "open, waiting or blocked.", "flags": ["--state"]},
      {"name": "waiting_on", "kind": "option", "type": "string", "many": false, "required": false, "help": "user, upstream, a staffer's name, or none.", "flags": ["--waiting-on"]},
      {"name": "held_by", "kind": "option", "type": "string", "many": false, "required": false, "help": "The specialist in the project holding it.", "flags": ["--held-by"]},
      {"name": "where", "kind": "option", "type": "string", "many": false, "required": false, "help": "Where the project tracks it in detail.", "flags": ["--where"]},
    ] },
  {"path": ["open-items", "update"], "help": "Change an open item's title, description, state, what it waits on, or where it is tracked (its manager's, or the user's).", "json": true, "parameters": [
      {"name": "item", "kind": "argument", "type": "string", "many": false, "required": false, "help": "An open item's ULID, or the last 6 or more characters of it; picked at a terminal."},
      {"name": "title", "kind": "option", "type": "string", "many": false, "required": false, "help": "A new title.", "flags": ["--title"]},
      {"name": "description", "kind": "option", "type": "string", "many": false, "required": false, "help": "A short description.", "flags": ["--description"]},
      {"name": "state", "kind": "option", "type": "string", "many": false, "required": false, "help": "open, waiting or blocked.", "flags": ["--state"]},
      {"name": "waiting_on", "kind": "option", "type": "string", "many": false, "required": false, "help": "user, upstream, a staffer's name, or none.", "flags": ["--waiting-on"]},
      {"name": "where", "kind": "option", "type": "string", "many": false, "required": false, "help": "Where the project tracks it in detail.", "flags": ["--where"]},
    ] },
  {"path": ["open-items", "delete"], "help": "Delete an open item once its manager has checked the work is done (its manager's, or the user's).", "json": true, "parameters": [
      {"name": "item", "kind": "argument", "type": "string", "many": false, "required": false, "help": "An open item's ULID, or the last 6 or more characters of it; picked at a terminal."},
    ] },
  {"path": ["open-items", "reassign"], "help": "Give an open item to a manager on this machine, or to a specialist, held by it in its manager's project (its manager's, or the user's).", "json": true, "parameters": [
      {"name": "item", "kind": "argument", "type": "string", "many": false, "required": false, "help": "An open item's ULID, or the last 6 or more characters of it; picked at a terminal."},
      {"name": "to", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A manager, or a specialist; picked at a terminal."},
    ] },
  {"path": ["trash", "list"], "help": "The trash: each entry, the title of the session in it, when it was trashed, and why, for a copy a send or a fetch left behind.", "json": true, "parameters": [] },
  {"path": ["trash", "add"], "help": "Move sessions to the trash, every store with them.", "json": true, "parameters": [
      {"name": "sessions", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Sessions off the staff and stopped; picked at a terminal."},
      {"name": "recent_minutes", "kind": "option", "type": "number", "many": false, "required": false, "help": "Refuse a session written this recently.", "flags": ["--recent-minutes"]},
    ] },
  {"path": ["trash", "restore"], "help": "Put a trashed session back where it came from.", "json": true, "parameters": [
      {"name": "entry", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A trash entry, or 8+ characters of its session ID; picked at a terminal."},
    ] },
  {"path": ["trash", "purge"], "help": "Delete trash entries permanently (the user only): the ones named, or every one the filters pass, which combine. With neither, they are ticked from the trash at a terminal.", "json": true, "parameters": [
      {"name": "entries", "kind": "argument", "type": "string", "many": true, "required": false, "help": "Trash entries, or 8+ characters of their session IDs; ticked at a terminal unless filtered."},
      {"name": "older_than", "kind": "option", "type": "number", "many": false, "required": false, "help": "Only entries trashed more than DAYS ago, at least 1.", "flags": ["--older-than"]},
      {"name": "moved", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Only the copies left behind when the session moved to another machine, by send or fetch.", "flags": ["--moved"]},
      {"name": "moved_to", "kind": "option", "type": "string", "many": true, "required": false, "help": "Only those copies whose session moved to HOST, as trust.yaml names it; repeatable.", "flags": ["--moved-to"]},
      {"name": "rotated", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Only a staffer's old sessions, trashed when it was rotated.", "flags": ["--rotated"]},
    ] },
  {"path": ["machine", "list"], "help": "The machines trust.yaml describes: home, ssh address, and how many staffers start at login.", "json": true, "parameters": [] },
  {"path": ["machine", "add"], "help": "Describe a machine in trust.yaml. This machine's home and derived ID are worked out here; another's are given, as `machine add` run there prints them.", "json": true, "parameters": [
      {"name": "host", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The machine's hostname; default: this one."},
      {"name": "home", "kind": "option", "type": "string", "many": false, "required": false, "help": "Its home folder (another machine only).", "flags": ["--home"]},
      {"name": "machine_id", "kind": "option", "type": "string", "many": false, "required": false, "help": "Its derived ID, as `machine add` prints it there.", "flags": ["--machine-id"]},
      {"name": "ssh", "kind": "option", "type": "string", "many": false, "required": false, "help": "user@address, if it accepts connections.", "flags": ["--ssh"]},
    ] },
  {"path": ["machine", "remove"], "help": "Take a machine out of trust.yaml.", "json": true, "parameters": [
      {"name": "host", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The machine's hostname; default: this one."},
    ] },
  {"path": ["permissions", "list"], "help": "Who may take each action: on a session, by the caller's relation to it; otherwise, by the caller's kind. As the rules stand, with what trust.yaml changed from the defaults marked *. A case of a command with a rule of its own is listed under it.", "json": true, "parameters": [] },
  {"path": ["permissions", "allow"], "help": "Allow an action to a relation or kind its default does not, or take back a deny.", "json": true, "parameters": [
      {"name": "action", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The action, as its command is typed; picked at a terminal."},
      {"name": "who", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A relation (user, manager, device-over-manager, …) or, for an action on anything else, a kind; picked at a terminal."},
      {"name": "case", "kind": "option", "type": "string", "many": false, "required": false, "help": "A case of the command with a rule of its own, as `permissions list` names it under the command; picked at a terminal where the command has cases.", "flags": ["--case"]},
    ] },
  {"path": ["permissions", "deny"], "help": "Deny an action to a relation or kind its default allows, or take back an allow.", "json": true, "parameters": [
      {"name": "action", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The action, as its command is typed; picked at a terminal."},
      {"name": "who", "kind": "argument", "type": "string", "many": false, "required": false, "help": "A relation (user, manager, device-over-manager, …) or, for an action on anything else, a kind; picked at a terminal."},
      {"name": "case", "kind": "option", "type": "string", "many": false, "required": false, "help": "A case of the command with a rule of its own, as `permissions list` names it under the command; picked at a terminal where the command has cases.", "flags": ["--case"]},
    ] },
  {"path": ["permissions", "edit"], "help": "Change who may take each action in a table of every rule, at a terminal: each change is one that `permissions allow`, `deny` or `reset` makes, and they are made together once the table is applied.", "json": true, "parameters": [] },
  {"path": ["permissions", "reset"], "help": "Put permissions back to their defaults: one relation's on an action, one action's, or all of them.", "json": true, "parameters": [
      {"name": "action", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The action; none resets every one."},
      {"name": "who", "kind": "argument", "type": "string", "many": false, "required": false, "help": "The relation or kind; none resets the whole action."},
      {"name": "case", "kind": "option", "type": "string", "many": false, "required": false, "help": "A case of the command with a rule of its own, as `permissions list` names it under the command; picked at a terminal where the command has cases.", "flags": ["--case"]},
    ] },
  {"path": ["preferences", "list"], "help": "Every preference, its value, and what that means; one not chosen says what holds until it is.", "json": true, "parameters": [] },
  {"path": ["preferences", "set"], "help": "Set one preference: to one of its choices, or for text, to what is typed.", "json": true, "parameters": [
      {"name": "key", "kind": "argument", "type": "string", "many": false, "required": false, "help": "One of finished-transcripts, fan-out-model, device-scopes-machine-bound, update-reminders, when-away, state-files, compact-when, rotate-when, lifecycle; picked at a terminal."},
      {"name": "value", "kind": "argument", "type": "string", "many": false, "required": false, "help": "One of its choices, or text; picked or typed at a terminal."},
    ] },
  {"path": ["config", "check"], "help": "trust.yaml and staff.d/ against this machine.", "json": true, "parameters": [] },
  {"path": ["config", "show"], "help": "trust.yaml as claudestra reads it, with each session's current name.", "json": false, "parameters": [] },
  {"path": ["config", "migrate"], "help": "Write trust.yaml in this claudestra's layout (the user, at a terminal).", "json": true, "parameters": [] },
  {"path": ["install", "login-unit"], "help": "Install the login unit, which runs `claudestra autostart` at login (the user only; docs/architecture.md §7).", "json": true, "parameters": [] },
  {"path": ["install", "guard"], "help": "Keep sessions out of claudestra's config: deny rules and a hook in Claude Code's user settings (anyone).", "json": true, "parameters": [
      {"name": "managed", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Print a drop-in for managed settings, and how to install it as root.", "flags": ["--managed"]},
    ] },
  {"path": ["install", "remote-control"], "help": "Turn Remote Control on for every session, which claudestra requires (the user only).", "json": true, "parameters": [] },
  {"path": ["install", "completion"], "help": "Install completion for claudestra and clost in the user's shell (anyone; the plugin does it at each start).", "json": true, "parameters": [
      {"name": "shell", "kind": "argument", "type": "string", "many": false, "required": false, "help": "zsh, bash or fish; default: the user's shell."},
      {"name": "print_only", "kind": "option", "type": "boolean", "many": false, "required": false, "help": "Print the script instead, for a shell set up by hand.", "flags": ["--print"]},
    ] },
]
