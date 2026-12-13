# claudestra: architecture

This document describes how claudestra is built: the facts about Claude Code's files it relies on, its data model, how actions run, the files it keeps, and how the plugin and the CLI talk to each other. See [design.md](design.md) for the principles and permission rules this implements, and [usage.md](usage.md) for the commands. Code comments refer to the sections here by number.

## 1. Overview

claudestra is a Python package with one command, `claudestra`, also installed as `clost`. It reads Claude Code's files directly, since Claude Code has no interface for most of what it needs, and it keeps no database: every command reads the disk again.

The Claude Code plugin in `plugin/` is TypeScript, written against Claude Code's hooks module. When a session starts, it checks that the pinned CLI version is installed. If it is not, by default the plugin installs nothing and shows the `uv tool install` command, because Anthropic's plugin directory does not accept a hook that installs software; with `auto_install` on, it runs the command itself. The command installs from this repository's release, or from the plugin's `source` setting, where a git URL without a version is pinned to the plugin's version. Once the pinned CLI is installed, the plugin runs `claudestra install guard` (§6.5) and `claudestra install completion` (§10) on every start, reminds the user to run `claudestra setup` until they have (§6.6), handles compaction (§6.8), and registers the tools. Each tool, `mcp__claudestra__<name>`, runs the CLI with typed arguments and returns its JSON output or its refusal, so the CLI stays the only implementation and permission rules can allow or deny each tool separately. There is a tool for every command a session may run; `tests/test_plugin.py` fails on a command that has none and is not named as the user's alone or terminal-only. The ten used most are registered with `isDeferred: false`, the rest behind ToolSearch. A command may run for at most ten minutes under the hooks module, so a tool that waits (`session_wait`, `session_compact`, `staff_rotate`, and `session_stop`, which may compact first) gives the CLI a timeout of at most 540 seconds.

The plugin also ships four skills: `claudestra:cli` (the commands and who may run them), `claudestra:sessions` (sessions on disk), `claudestra:coordination` (messaging, briefing, and handing work to other sessions), and `claudestra:fan-outs` (running many subagents on one job). They are separate so that each one loads when its task comes up.

## 2. Rules the code follows

- The caller comes from the process chain (§6.4), never from an argument, and an action takes it from the context.
- Each action declares who may take it, in its own file. `actions/permissions.py` works out relations and refuses with the reason. `ops/` and `runners/` never check who is asking.
- Restricted mode refuses whatever is reserved for the user whenever a Claude process is in the chain.
- Actions read the model and the config from disk, and read them again inside the lock before running (§5).
- The action class tree is at most two levels deep. Shared work goes in `ops/` and `runners/`, not in further base classes.
- Only claudestra writes `trust.yaml` and `staff.d/`.

## 3. Facts it rests on

Claude Code's documentation calls its on-disk format internal and liable to change in any release. claudestra therefore reads it defensively, checks `version` fields, and verifies each fact below with a named `claudestra doctor` check, which reports pass, fail, or not observable. An action refuses while a check it depends on fails. A check on a fact no action relies on only warns:

- `versions` and `record-types`, since Claude Code updates every few days, the facts an action depends on are checked separately, and a move rewrites `cwd` in a record of any type;
- `env-session-id`, since the caller is identified from the process chain (§6.4);
- `bridge-ids`, since a mismatch makes a lookup by Remote Control ID miss rather than find another session;
- `subagents`, which only `audit` reads;
- `claude-agents`.

The `versions` warning is expected after most Claude Code updates, because claudestra's list of checked versions trails Claude Code's releases. The facts were established against Claude Code 2.1.296 and its documentation, and checked again against 2.1.301 (code.claude.com/docs: sessions, claude-directory, agent-view, env-vars, cli-reference).

**Identity**

- A session ID is a UUID, and names the session's transcript.
- A running session has `~/.claude/sessions/<pid>.json` (`pid`, `sessionId`, `cwd`, `procStart`, `kind`, `status`, `name`, `nameSource`, `bridgeSessionId`, `messagingSocketPath`, `pidDomain`, `version`), next to a secret `<pid>.<hex>.key` that claudestra never reads. `procStart` is field 22 of `/proc/<pid>/stat`. A session counts as running only when the file exists and its `procStart` matches the live process. A clean exit removes the file and the messaging socket, and a crash can leave either behind.
- Child processes get `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PID`, and the messaging socket. After `--continue` or a bare `--resume`, the session ID there may be the one the process started with, which is one reason claudestra identifies the caller from the process chain instead (§6.4).
- Remote Control IDs appear as `session_<x>` (pid file, environment) and `cse_<x>` (transcripts, job state), with the same suffix. A background job is identified by the first eight characters of its session's ID.

**Where sessions are filed**

- A transcript is `~/.claude/projects/<slug>/<sessionId>.jsonl`. The slug is the folder the session started in, with every character other than an ASCII letter or digit replaced by `-`. The slug is lossy: `a b`, `a.b`, `a-b`, and `a/b` all give the same slug, so a slug cannot be turned back into a folder. Past 200 characters, Claude Code truncates the slug and appends a hash claudestra cannot reproduce, so claudestra refuses such a folder as a destination.
- In a multi-root workspace, each folder other than the first has a slug folder holding `.session-aliases`, one line naming the slug folder its sessions are filed under instead (the first folder's). claudestra follows that redirect wherever it works out where a folder's sessions are filed.
- `--resume <id>` searches every project and resolves only when exactly one holds the ID, so a duplicated transcript cannot be resumed. Resuming from any folder other than the one a session is filed under forks it, so a staffer's folder must be exactly that folder, with redirects followed (§6.2).
- Next to a transcript, `<id>/` holds `subagents/agent-<id>.jsonl` with `.meta.json`, `tool-results/`, and `custom-title.json`. A session that changed directory is split, with later tool results under the new folder's slug. Set-aside copies (`<id>.orphaned-…`, `<id>.jsonl.superseded-…`) sit next to a transcript.
- Other stores are keyed by session ID: `file-history/`, `session-env/`, and, documented but rarely seen, `uploads/`, `dev-mods/`, and `image-cache/`. `jobs/<short>/state.json` holds a background job's own `cwd` and transcript path. Lines in `history.jsonl` name sessions, and `~/.claude.json` keeps a `lastSessionId` per project; claudestra writes neither.
- Stores can hold symlinks. A session continued into another may have its subagent transcripts linked to the files under the old one. Readers therefore treat an unreadable file as unreadable rather than failing, comparisons use `lstat`, and `trash`, `move`, `send`, and `fetch` refuse a session whose stores hold a link or are the target of one, until the user settles which session owns the file (§9).
- Each slug folder may hold `memory/`, the project's auto-memory, which belongs to the project rather than to a session. claudestra never moves or trashes it, and `--copy-memory` copies it along with a session (§8).

**Transcripts**

- Records link by `uuid` and `parentUuid`. There is no fork field, so a fork shows only as `uuid`s shared between two transcripts. Compaction stays in the same file, as a `system` record with `subtype: compact_boundary` followed by a `user` record with `isCompactSummary: true`.
- Metadata records are appended repeatedly, and the last one wins: `custom-title` and `agent-name` (both written by `/rename`, along with `<id>/custom-title.json`), `ai-title`, `bridge-session`, `last-prompt`, `cost-state`, `mode`, `permission-mode`, `continued-in`, and others. None holds a path. `claude_fs.KNOWN_RECORD_TYPES` lists the known record types, and `doctor` reports any other.
- From 2.1.300, `api-request`, `api-request-blob`, and `api-request-shape` records log the requests sent to the API. They carry the session's ID but neither a `uuid` nor a `cwd`, so forks, moves, and the counts in `summary` skip them. By 2.1.345, `api-request-route` (the provider and credential a request went through), `session-owner` (the account and organisation), `tools-used` (the session's tool list), and `data-flow-records` and `data-flow-incomplete` (where content a session handled came from) are written too; none holds a path, and claudestra reads none of them.
- User records carry `origin.kind` (`human`, `peer`, `task-notification`), which separates the user's prompts from messages relayed by other sessions.
- Subagent transcripts' message records carry `isSidechain: true` and a session ID, normally the parent's. `claudestra audit subagents` works out which session a subagent belongs to.
- Lines can hold invalid UTF-8 from truncated tool output, so a rewrite works on bytes and changes only the `cwd` values.

**Claude Code's own commands**

- `claude agents --json --all` is the supported view of background sessions. `jobs/*/state.json` and the daemon's files are not a stable interface.
- `claude project purge [path]` deletes a whole project, including its `memory/`, and there is no per-session delete; `cleanupPeriodDays` deletes by age. This is why claudestra has its own trash (§9).

## 4. The model

Every command computes these objects from disk:

- **Machine**: a hostname, and claudestra's derived machine ID. The ID is HMAC-SHA256 keyed by `/etc/machine-id` over claudestra's app ID, cut to a version-4 UUID, as `systemd-id128 machine-id --app-specific` computes it. claudestra never writes the raw `/etc/machine-id` anywhere that leaves the machine. `trust.yaml` pins each machine's derived ID next to its hostname, and claudestra changes nothing where the two disagree, so a renamed or cloned machine cannot pass as another.
- **Session**: keyed by its ID. It holds only the ID and reads everything else when asked: its names (latest first, used as labels only and never trusted for authority), the slugs holding its transcript, its folder, its runs and jobs, and its stores. Its folder is the one it started in, if that is filed under its slug, and otherwise the one known folder filed there. Any of these finds it: the full ID, an 8+ character prefix, a Remote Control ID, a job's short ID, or its title.
- **Run**: a live process hosting a session, keyed by pid and `procStart`. A session has at most one run; two runs mean a fork in progress.
- **Staffer**: a session with a staff file. In the code it is `Staffer`, a subclass of `Session`, which adds what needs the staff file: its name on the staff, its folder on each machine, its scope, whether it lives on this machine (`resident`), its managers, and whether it starts at login. A session can join or leave the staff at any time, so a staffer reads its staff file each time it is asked, and refuses once the file is gone.

Code that does not care whether a session is on the staff asks the context for a session (`Context.session`) and, where it matters, checks `on_staff` and fetches the staffer explicitly. Code that needs a staffer asks for one (`Context.staffer`), which refuses a session that is not on the staff.

claudestra keeps its own state under `$XDG_STATE_HOME/claudestra/`: the log, the lock, backups of what it rewrites, the compaction requests (§6.8), and `metrics.json`, a cache of what `ops/metrics.py` found in each transcript. Transcripts only grow, so a later scan reads only what was appended; one replaced (a new inode, as `session move` writes), shorter, or changed before where the last scan ended is scanned again from the start. It stages transfers under `$XDG_CACHE_HOME/claudestra/`.

## 5. Actions

Every command is an action, with a subject, a verb, and an object. The subject is the caller (§6.4), the verb is the action's class, and the object is a session, a staffer, a trash entry, a machine, or nothing. Each action is its own file under `actions/`, and implements four methods:

| Method | Purpose |
| :--- | :--- |
| `check()` | Is it well formed, and possible now? For example, a name is one line, a folder exists, the session is stopped, and nothing unsent sits in its prompt. |
| `authorize()` | May this subject take it? Each action declares its rule as `who` (§6.1). |
| `describe()` | What will happen, line by line, for the confirmation and `--dry-run`. |
| `run()` | Do it. |

`Action.perform` runs every action in the same order:

1. The preamble: this machine matches `trust.yaml` (except for `machine add`, which adds it), the config has no errors, `--home`, `--config`, and `$CLAUDESTRA_CONFIG` are honoured only for the user, and the `doctor` checks the action depends on pass.
2. `check`, `authorize`, and `describe`, then show the plan. `--dry-run` stops here. At a terminal the user is asked to confirm (`-y` skips this), and a session is never asked.
3. Inside the lock, read the disk again, run `check` and `authorize` again, and refuse if the plan changed while the user was deciding.
4. `run`, then read the disk again for whatever reads next.

The lock is not waited on: a second claudestra that wants to change something is refused. An action changes this order only through flags, never by overriding `perform`. `changes = False`, for reading actions, skips the confirmation and the lock. `locks = False` skips the lock, for `attach`, whose process becomes tmux, and for `compact` of a running session, since the session may run claudestra while it updates its records (§6.8).

**Undoing.** An action that can be undone sets `reversible` and implements `undo()`. `Action.__init_subclass__` refuses, at import, an action that claims one without the other, or that declares no `who`. An operation that fails partway puts back what it did (`ops/common.Journal`, and for a transfer, on both machines) and reports it.

**Grouping actions:**

- A **transaction** runs actions all or nothing. Every action is checked and authorized before any runs, and they run in order under one lock. If one fails, the ones already run are undone, newest first; every undo is attempted even if one fails, and the original failure is reported. Only the last action may be one that cannot be undone, so nothing after it can fail. `audit --fix` runs as a transaction. The same action on several things, such as `trash add` or `session stop` given several sessions, is not one: each is a separate action, done or refused on its own (design.md §2).
- A **workflow** runs steps in order with waits between them, and is not all or nothing. It stops at the first failure, runs its closing steps (such as stopping what it started), and reports how far it got. Every step is authorized before the first one runs, so a workflow is never refused halfway. `compact` is a workflow (§6.8).

**Spawning.** claudestra chooses the new session's ID and passes it with `--session-id`, so the session can be named and reached from the start. It starts the session in the user's default permission mode, never the spawner's. With `--staff`, it hires the session before starting it, and takes the hire back if the session fails to start or exits at once.

**Typing and renaming.** `type` refuses a session that is mid-turn, or whose prompt holds unsent text. A running Claude Code appends its own title records, and the last one wins, so `rename` of a running session types `/rename` into its window and waits for `custom-title.json` to show the new name, instead of writing the files. A session running outside claudestra's tmux cannot be renamed this way, and is refused.

**The audit** reports each kind of problem as its own class in `audit_errors.py`: forks, subagent copies, links, broken redirects, a session filed under two slugs, two runs of one session, orphaned stores, stale pid files and keys, orphaned jobs, slugs several known folders share, stale project entries, and staffers whose staff file name differs from their session's title. A problem that claudestra can fix safely returns the fixing action from `fix()`. `audit --fix` collects those, authorizes each as its own action, runs the ones the caller may take as a transaction, and reports the rest with the reason. Currently the only fix brings a staff file's name into line with its session's title, as after `/rename` typed inside the session. A folder mismatch is reported and never fixed automatically, since following it could widen a manager's reach.

**Restricted mode** is decided in `context.py` from the Claude processes in the chain, and claudestra prints them on stderr before anything else.

## 6. Config and trust

### 6.1 `trust.yaml` and the permission rules

`trust.yaml` is one file for all of the user's machines, since sessions move between them. Only claudestra's commands write it (`staff scope`, `staff autostart`, `tags`, `machine`, `permissions`, `config migrate`), in claudestra's own layout: machines first, then sessions, each session ID followed by a generated comment with its current name. A write must read back as intended, and every change can be undone.

```yaml
version: 2                # the layout, below
machines:
  <hostname>:
    home: <its home folder>
    machine_id: <claudestra's derived ID, §4>
    ssh: <user@address>   # only on a machine that accepts connections (§8)
    autostart:            # staffers started at login on this machine (§7)
      - <session ID>
    protected:            # tagged folders (§6.3)
      - folder: <folder>
        tags: [<tag>, ...]
sessions:
  <session ID>: # <its name, generated>
    scope: device          # or: folder; only for a staffer
    tags: [<tag>, ...]     # its own tags (§6.3)
permissions:               # only what differs from the defaults (design.md §4)
  <action>:
    allow: [<relation or kind>]
    deny: [<relation or kind>]
```

**Versions.** Every config file has a layout version, written as `version` (a file without one is version 1): `trust.yaml` is at version 2, `preferences.yaml` at 3, the staff files and the open-items files at 1. `ops/migrate.py` holds each kind's current version and its steps, each a function taking the file as plain data from version N to N+1 and saying what it changed. `trust.yaml`'s version 1 wrote `protected` as a plain list of folders and named actions in `permissions` by version 1's names (`start` for `session start`, `trust grant` and `trust revoke` for `staff scope`, and so on); `preferences.yaml`'s version 1 had `compact-before-stop` and `compact-at`, which are retired, and lacks the preferences version 2 added, which a release reading only version 1 would drop the next time it wrote the file. Version 2 called `compact-when` `compact-at-stop`. claudestra reads an older file by applying the steps in memory, so the rest of the code, and `schema.py`, read only the current layout. A file is written only in the current layout, so `ops/trust_file.change` and `preferences set` refuse to change a file in an older one. `config migrate`, the user's at a terminal, writes every older file out at its current version, as one action that can be undone, and the CLI offers it on the user's first terminal command after an update. A file newer than this claudestra is refused, asking the user to update; `preferences set` leaves such a file alone rather than putting it aside as unreadable. Dropping support for an old version, its reading and its step, is the user's decision when a release does it.

**Machines' records.** The config folder is shared between the user's machines, which may run different releases. So each machine keeps `machines.d/<hostname>.yaml` in it, written by that machine alone, as open-items files are: its claudestra version and the newest layout of each kind it reads. Every command rewrites it when it differs, and only then. `config migrate` refuses a step whose layout another machine in `trust.yaml` cannot read by its record, naming the machine; a machine with no record counts as reading version 1 of each kind. `doctor`'s `config-sync` check warns while another machine has left no record, which means it has not run a recent claudestra or the folder is not synced.

**Reading.** `trust.yaml`, each staff file, and `preferences.yaml` are read through pydantic models in `schema.py`, in their current layouts. Where an entry fails, claudestra reports it in its own words for that part of the file, drops the entry, and reads the rest again, so one bad entry never costs the others; `config check` lists what was dropped.

A scope belongs to a staffer: `staff scope` refuses a session that is not on the staff, and a scope whose session is neither on the staff nor dismissed is a config error. A dismissed staffer's scope stays in the file, but nobody holds it until the staffer is rehired.

Each action declares its rule as `who`, using one of four classes from `actions/permissions.py`:

- `Relations`: the subject's relations to the session the action acts on;
- `ToFolder`: for hiring, the relation the subject would have to the specialist, worked out from the folder it will work in;
- `Kinds`: the kinds of subject allowed, for an action whose object is not a session;
- `Anyone`: for reading actions, and for `audit --fix`, whose fixes are authorized as their own actions.

A rule can also carry `also` rules under their own keys, such as `rotate a staffer in trust.yaml`, which the action applies in place of its base rule in the cases they cover. `matrix()` collects every rule, `claudestra permissions list` prints it, and `tests/test_design.py` checks design.md's tables against it. Each rule lists what the config may add to it (`grantable`), and `effective()` applies the overrides from `trust.yaml`; `claudestra check` reports an override it cannot apply, which is ignored.

A manager's folder is the one its staff file gives, counted only when its session is filed there and its process runs there. A specialist's folder counts when its session is filed there, or, for a spawned session whose transcript Claude Code has not written yet, when its staff file names a folder on this machine alone, so that a manager can stop and dismiss a spawn that never got going.

A staffer lives on one machine (`Trust.home`): this one if its transcript is here, else the one other machine its staff file names, or, for that spawn not yet filed, this one when its staff file names no other. Who it answers to is worked out there, from its staff file's folders on that machine with that machine's home from `trust.yaml`: its managers are the folder-scope staffers living there whose folder holds its own, and with none, the device scope living there (`Trust.boss`, `Trust.managed_by`). So a staffer given a folder here by `staff local-folder assign` answers to no one here, and a manager visiting with a folder here manages nothing here. A device scope's relation to a staffer that lives elsewhere is `device over a visitor`, whatever its scope.

### 6.2 Staff files

A staffer's staff file is `staff.d/<session ID>.yaml` in the config folder (`$XDG_CONFIG_HOME/claudestra/`), named by the full session ID, which appears nowhere else in it:

```yaml
name: <its name on the staff>
folder:
  <hostname>: <the folder it works in there, ~ for the home folder>
description: <what it works on>
history:  # the sessions it had before, oldest first; only after a rotate
  - session: <an earlier session ID>
    rotated: <the exact time, ISO 8601 with its UTC offset>
    reason: <why>
pending_rotation:  # only while a rotation waits for the staffer's next start
  reason: <why>
  brief: <the brief its new session is given>
  by: <who logged it>
  logged: <the exact time, ISO 8601 with its UTC offset>
```

- `staff hire` writes a staff file with a header saying claudestra wrote it, and `session rename`, `session move`, `session send`, `fix-name`, `staff describe`, and `staff local-folder` change it. `claudestra config check` warns about a staff file claudestra did not write.
- Dismissing moves the staff file to `staff-dismissed.d/` unchanged. The session and any scope it holds are untouched. Hiring a dismissed session moves the file back, with any new values written over it, and the scope comes back with it.
- `staff rotate` refuses a running staffer, and on a stopped one only writes `pending_rotation`, which `--cancel` removes; an older claudestra ignores the key. The staffer's next `session start` (which `restart` and `autostart` go through) carries the rotation out instead of resuming it, under the start's own rule, since who may rotate was settled when it was logged: it moves the staff file to the new session's ID, adding the old session to its history and dropping `pending_rotation`, and moves the scope and any autostart entries in `trust.yaml` to the new ID. Managers are worked out from folders, so a rotated manager's staffers follow it with nothing rewritten. The new session starts in the staffer's folder with an opening prompt written from its staff file, followed by the brief. An old session with a transcript on this machine goes to the trash. If the new session does not start, all of it is undone and the rotation stays pending.
- A session ID resolves to the staffer whose staff file names it, either as its current session or in its history, so an ID written before a rotation, in an open item or anywhere else, still reaches the staffer. `staff history list` combines the history with the staffer's hires, dismissals, renames, and descriptions from claudestra's log, which each machine keeps separately. Dismissals and rehires are not recorded in the staff file, since they do not change the session ID.
- A staffer's folder must be exactly the folder its session is filed under, with redirects followed, since resuming from any other folder forks the session (§3). Where the transcript records the folder the session started in, it must be that very folder, since folders can share a slug. Folders are compared by exact slug, `claudestra check` reports a mismatch as an error, and `start` refuses it.
- `autostart` in `trust.yaml` decides whether a staffer starts at login, and an `autostart` key in a staff file is an error.

### 6.3 Tags

A tagged folder covers a session if the session's folder is inside it, or if the session's slug equals the folder's slug or begins with it followed by `-`. Both tests apply, so a folder that only shares a slug cannot slip past, and the slug test errs towards covering more. `Trust.tags` gives a session's tags: its own, from `sessions`, and those of every tagged folder covering it, on this machine or, for a fetch, on the other one. The checks sit where each operation is decided: `ops/move.plan` (`folder-bound`), `ops/transfer` (`machine-bound`, `folder-bound`), the `trash` and `rotate` actions (`no-trash`), `ops/trash.purgeable` (`no-purge`). A trash entry's manifest records the session's tags when it was trashed, so `no-purge` holds after its folder is gone; the copy a send or a fetch leaves behind carries none, since its conversation lives on at the destination. `send` also requires the user to type the session's full ID, since what a transcript read is not visible from its folder.

### 6.4 Identifying the caller

`proctree.py` walks the caller's process chain and finds every Claude process in it, by executable or command name `claude`, or by a live session file naming the process, and maps each one to its session through its pid file. The nearest Claude process is the subject: its session, with the scope `trust.yaml` gives it while it is on the staff. claudestra refuses a Claude process with no matching session file, a process with Claude Code's environment variables but no Claude process above it, and a process with no terminal. With no Claude process in the chain, the subject is the user, at a terminal. The login unit is recognised by its systemd invocation ID and its own cgroup, which a `systemd-run` started by a session cannot fake. Test stand-ins are honoured only for the user, or on a separate tmux socket.

### 6.5 Keeping sessions out of the config

Claude Code protects `~/.claude/`, but not `$XDG_CONFIG_HOME/claudestra/`. These protect it, tested against Claude Code 2.1.296:

- **Deny rules** in Claude Code's settings, `Read(//home/*/.config/claudestra/**)` and `Edit(//home/*/.config/claudestra/**)`, plus the resolved path where `$XDG_CONFIG_HOME` is set elsewhere, since a rule does not expand variables. They hold in every permission mode, including bypass, and catch the built-in tools and the shell's common file commands (`cat`, redirects, `sed`, `mv`, `cp`). They do not catch an interpreter opening the file itself.
- **The sandbox**, with the folder under `sandbox.filesystem.denyWrite` and `denyRead`, and `allowUnsandboxedCommands: false`. It catches the interpreter, and leaves the user's systemd bus unreachable, so a session cannot start a process outside it.
- **A `PreToolUse` hook**, `guard.py` in the config folder, run by claudestra's own Python; only the hook's entry in the settings names this machine's paths. It refuses a tool call whose path lies in the folder (resolved through links), or whose shell command holds a word that resolves into it. Each word, and each run inside a word that starts at the root, `~`, or a variable, is expanded and resolved, a relative one against the session's folder. So it refuses `cat ~/.config/claudestra/trust.yaml` and an interpreter opening `$XDG_CONFIG_HOME/claudestra/…`, which the deny rules miss, while a command that only mentions the folder's name, such as a search of these docs, runs. It refuses everything to a session working inside the folder, and refuses an edit of the settings that would remove it. Hooks hold in every permission mode, including bypass, tested against 2.1.296. It fails open on input it cannot read, rather than block every call.
- A session running with permissions bypassed can remove rules and hooks from the user's own settings (the hook refuses an edit that would remove it, but not an interpreter writing the file). Rules in managed settings (`/etc/claude-code/managed-settings.d/`) cannot be removed that way, but installing them needs root.

`claudestra install guard` writes `guard.py` and adds the deny rules and the hook to `~/.claude/settings.json`, keeping everything else. Where the user has turned the sandbox on, it also hides the config folder from the sandbox and lists `claudestra *` and `clost *` under `sandbox.excludedCommands` (a bare name does not match a command with arguments), so that claudestra, which reads the config, runs outside the sandbox. Turning the sandbox on, and `allowUnsandboxedCommands`, are left to the user. The guard only adds protection, so anyone may install it, a session included, and nothing in claudestra removes it except `uninstall`. With `--managed` it changes nothing and prints a drop-in for `/etc/claude-code/managed-settings.d/claudestra.json`, with the command that installs it as root. `claudestra doctor guard` fails while a rule or the hook is in neither the user's settings nor managed settings, or while `guard.py` differs from what claudestra writes. `guard.py` is the same on every machine: it finds the config folder from its own location and the home folder at run time, so a config folder synced between machines carries it unchanged.

### 6.6 Setup and preferences

`claudestra setup` runs only at the user's terminal, since every step except the guard and completion is reserved for the user. Each step is an action authorized on its own, so setup can do nothing the user could not do with the commands one by one, and it skips steps already done.

Preferences live in `preferences.yaml` in the config folder, so they are the same on every machine. Sessions read them through `claudestra preferences list`, since the guard keeps them out of the folder. Each preference is a choice of words or text, and `preferences.yaml` carries a version, read and refused as `trust.yaml`'s is; a value a preference does not take reads as unchosen, and `config check` reports it. An unset preference means the session should ask the user, unless the preference says what holds until it is chosen. Most are read only by sessions; claudestra itself acts on `device-scopes-machine-bound`, `update-reminders` and `compact-when`.

Update reminders run only at the user's terminal, at most once a day. claudestra asks the git remote it was installed from, as uv recorded it, for its newest release tag, and reports on stderr when that is newer than the running version. It never prompts for a password, stays quiet when the remote cannot be reached, and never shows the reminder to a session. Editable and local-folder installs are never checked.

### 6.7 Open items

Each manager's items are `open-items.d/<its session ID>.yaml` in the config folder. Only the machine the manager lives on writes the file, so a config folder synced between machines never has two machines writing one file.

```yaml
items:
  - id: <a ULID: when it was made, then random>
    title: <what is open, in a line>
    description: <a short description>
    state: open | waiting | blocked
    waiting_on: user | upstream | <a staffer's session ID>
    held_by: <the session ID of a specialist in the project holding it>
    where: <where the project tracks it in detail>
```

Tables show the last eight characters of a ULID, since the first ones encode the time it was made, and commands accept the full ULID or a unique ending of six or more characters. `reassign` works on this machine only, since the other machine may not accept connections; an item for a manager there is deleted here and added there by hand. `staff rotate` takes a manager's items with it. `audit` reports items nobody keeps: those of a manager that is off the staff, holds no scope, or whose conversation is gone, and items held by or waiting on a staffer no longer on the staff.

### 6.8 Compaction

The plugin handles compaction for staffers so that their records are up to date before the conversation is compacted (see usage.md for the behaviour). It never compacts on its own: Claude Code's automatic compaction keeps a busy staffer's context in bounds. `plugin/hooks/compact.ts` holds the logic, separate from Claude Code's API so tests can stand in for it, and `plugin/hooks/register.ts` connects it to the `session.compact` and `turn.complete` hooks.

The plugin cannot tell an automatic compaction that can wait from one that cannot, because Claude Code reports its threshold, idle compaction, and a prompt that is already too long as the same trigger. It therefore never holds an automatic compaction, and instead adds a note at 90% of the automatic point. Claude Code also does not report a compaction the plugin started back to the plugin, so the plugin resets its own state after one.

`session compact` reaches a running session through the plugin when the plugin is loaded there, and otherwise types `/compact` into the session, which needs it running in claudestra's tmux. The two communicate through files in `compact/` in claudestra's state folder:

- the plugin writes `<session>.plugin.json`, naming the session's pid, once the pinned claudestra is installed;
- claudestra writes `<session>.request.json`, with an id, the instructions, whether to update the records first, whether to compact however small the context, and `compact: false`, which asks for the records turn alone, which `session stop` asks of every running staffer before it stops it;
- the plugin checks for a request every five seconds and answers in `<session>.answer.json`, under the same id, with either `compacting` or the reason it will not. To the records turn alone it answers `recording`, then `recorded` once the turn ends (or `skipped`, if it was interrupted), after which `session stop` waits for the session to settle and stops it. Plugins before 0.5.2 do not know `compact: false`, and a staffer running one is stopped without the records turn; the plugin's marker gives its version (`ops/compact.records_alone`). A stop that gives the records turn, or compacts first, takes no lock, since the session runs claudestra in that turn.

If no answer arrives within 30 seconds, claudestra withdraws the request and types `/compact` instead. The plugin cannot delete files, so claudestra prunes the folder whenever it asks, removing markers whose process is gone and answers older than a day. Compacting a running session takes no lock, since the session may run claudestra while it updates its records. A stopped session is resumed in claudestra's tmux, compacted without the records turn regardless of its size, and stopped again.

## 7. Runners

- **tmux** (`runners/tmux.py`): one tmux session, `claudestra`, with one window per session it runs. The window shows the session's name and is found by its session ID, stored in the window option `@claudestra_session`, so a rename never loses it (renaming a running session renames its window too). A runner receives only what it needs (`Launch`: the ID, the name, and the folder). A staffer runs under its name on the staff, from the folder its staff file gives, and any other session under its title, from the folder it is filed under. Remote Control is turned on with the same name. `remain-on-exit` is set before the session starts, so a session that exits at once leaves its window for `attach`. No Claude Code environment variable reaches the window, either from the caller or from a tmux server someone else started, and its `PATH` puts the folders of `claude` and `claudestra` first, so a session the login unit starts can call both. `start` waits for the run's session file and reports its pid. `stop` sends two Ctrl-Cs, then SIGTERM, and refuses a session mid-turn without `--force`.
- `attach` opens a viewing session of its own, grouped with claudestra's, so switching windows moves no one else who is attached; the viewing session closes when the user detaches.
- A run the user started outside claudestra's tmux is visible to claudestra, but never stopped by it.
- **The login unit**, `claudestra-autostart.service`, is a one-shot systemd user unit that runs `claudestra autostart` at login. It records the exact paths of `claudestra` and `claude` found when it is installed, since the systemd user manager's `PATH` need not include them. When either moves, the unit must be reinstalled, and `claudestra doctor login-unit` reports a unit that differs from what claudestra would write.

### 7.1 Remote Control

Claude Code reads `remoteControlAtStartup` as follows, tested against 2.1.300. `false` in a folder's own `.claude/settings.json` or `settings.local.json` turns it off there, whatever else says, and a folder's settings cannot turn it on. Otherwise managed settings decide where they set it, then the user's `~/.claude/settings.json`, then an older copy in `~/.claude.json`.

`claudestra doctor remote-control` fails while it is not on at the user level, or while a staffer's folder on this machine turns it off, and `start` refuses until it passes. `start` also passes `--remote-control` for the sessions it runs. `claudestra install remote-control` sets it in the user's settings, keeping everything else; it refuses where managed settings turn it off, and leaves a folder's own settings to the user.

## 8. Moving between machines

- Only a machine with an `ssh` address in `trust.yaml` accepts connections, so a transfer always runs on the other machine. The far side is checked by hostname and derived machine ID first. It runs `portable.py` and `remote_helper.py`, shipped as one script, and needs no claudestra installed.
- A transfer moves a session's stores, with its subagents and file history, but not the project's `memory/`. The destination folder comes from the staffer's staff file for that machine, or from `--to`. Home folders differ between machines, so they are mapped too, and the destination slug is worked out on the destination.
- The transfer refuses if the session is running on either side, is tagged `machine-bound` or `folder-bound` there, or already exists at the destination. It then stages the files, rewrites the `cwd` fields, copies, verifies checksums on both sides, and only then moves the source's stores to its trash. A failure partway takes back whatever arrived, so the session keeps one home.
- A background job's `state.json` is not carried, since it belongs to the machine's supervisor.
- With `--copy-memory`, the project's memory is copied to the destination's project after the session arrives. Only files missing there are added, and a file there that differs refuses the whole move before anything changes. A memory copy that fails after the session has moved is reported, and the session stays where it arrived.

## 9. Moving, removing, and settling sessions

**Moving.** Claude Code labels a session by the folder it started in, so a session moved to another folder, or whose project folder was renamed, otherwise shows a wrong or missing folder. `move` takes every store with the session, merges a split session's folders, and changes only the `cwd` fields, since messages, tool calls, and tool results mention paths as they were at the time. `--exact` rewrites only the launch folder itself, for a session that also did real work in that folder's subfolders. `send` and `fetch` do the same between machines.

**Trash.** `trash` moves every store of a session into claudestra's trash with a manifest, `restore` puts it back exactly, and only `purge` deletes. `trash` refuses a running session, including one that is open but idle, since such a session writes a stub back when it exits once its files are gone, and the stub then appears as a duplicate. A crash leaves no session file, so `trash` also refuses a session written in the last few minutes. It refuses a staffer, which must be dismissed first, and refuses anyone but the user a session tagged `no-trash`. When `session send` or `session fetch` moves a session, the copy left behind goes to that machine's trash with a manifest recording the destination (`moved_to`), so `purge --moved` or `--moved-to HOST` can remove only those copies. A bulk purge skips entries tagged `no-purge`.

**Forks.** A fork is a session whose transcript begins with a copy of another's: from `--fork-session`, a resume that branched, or the same session resumed in two places at once. The copied records keep their `uuid`, so two transcripts that share any `uuid` are copies of one history. `audit forks` groups them, and for each copy counts the records no other copy has and, among those, the prompts the user typed. A copy with no prompts of its own is contained in the others and is redundant. A copy with prompts of its own holds history the others lack, and the user decides which to keep. The check is per machine, since transcripts are not synced.

**Linked subagent transcripts.** A session continued into a new one may read some subagent transcripts through symlinks to the files under the old session, so two sessions share one file. Following the links makes them look like identical copies, and removing one copy leaves the links dangling. claudestra therefore compares with `lstat`, and `trash`, `move`, and `send` refuse either session until the user decides which one owns the file. `audit links` lists them.

## 10. The package

```
claudestra/
  README.md, AGENTS.md, SECURITY.md, LICENSE, NOTICE
  docs/                 usage.md, design.md, architecture.md, privacy.md
  pyproject.toml, uv.lock
  src/claudestra/
    context.py          the one context per process: Claude Code's files, this machine, the config,
                        the subject, and the Claude processes in the chain
    session.py          Session and Staffer
    actions/            one file per action; base.py holds Action, SessionAction, ReadOnlyAction,
                        Transaction and Workflow; permissions.py the relations and the rules
    audit_errors.py     what the audit finds, one class per kind of problem
    portable.py         what both machines do, standard library only, shipped to the other machine
    remote_helper.py    the other machine's side of send and fetch
    claude_fs.py        read-only readers of Claude Code's files; the only module that knows the format
    model.py            the records read from disk; alias resolution
    schema.py           pydantic models of the files claudestra keeps, read entry by entry
    trust.py            trust.yaml and the staff files, read through schema.py
    proctree.py, caller.py   who is calling
    checks.py           claudestra doctor
    runners/            the tmux runner, and Launch
    ops/                the work on files, with no permission checks of their own
    cli/                the command line: base.py holds the app, its global options and the groups; a module
                        per group (session.py, staff.py, tags.py, …) and top.py for the commands about
                        claudestra itself, the machine or the caller; select.py finds the object,
                        output.py prints what each command returns, listing.py makes lists
  plugin/               the Claude Code plugin: hooks/ (TypeScript), skills/, tests/
  tests/                against fixture homes, a fake /proc, a stand-in for the other machine and for claude
```

**Selecting objects.** Every argument that names a session, staffer, trash entry, machine, folder, or choice goes through `cli/select.py`. A value given on the command line is used as given. A value left out at a terminal is picked from a table the command narrows by declaring what it allows (`staff=False`, `running=False`, `scoped=True`, a staffer `on` a machine, and, for the tags picker, each target's current tags ticked). A value left out with no terminal, as when a session runs claudestra, makes the command refuse and name what to give. No command builds its own picker.

**Output.** Every command returns its result, and the app's result callback prints it through `cli/output.py`, as text at a terminal or as JSON with `--json`, so no command prints its own JSON. A reading command returns a `Shown`, its record and how it reads at a terminal, with the exit status it ends with. A changing command returns its `Changes`: one entry for each thing it acted on, with its plan, whether it ran, the lines it reported and what its run returned, or why it was refused. At a terminal a change is printed as it happens, since it may take a while and asks before it runs; with `--json` nothing is printed until the record, `{"dry_run": …, "changes": […]}`, and at a terminal a change then needs `--yes`, since its plan is not shown. A refusal of the action is part of the record and makes the command exit 1. A change that is in place already (an autostart already off, a permission already allowed, a tag already there) is not a refusal: the action raises `Unchanged`, a kind of `Refused`, and the record gives it as `unchanged`, printed as "nothing to change", exiting 0; an error that ends the command before it has a result, such as a session that cannot be found, goes through `ui.fail`, as JSON on standard error under `--json`. So does a usage error, an option, argument or value the command line rejects: `cli/base.Group` catches it wherever it is raised and gives it as `{"error": "usage: …"}`, exiting 2 as typer does, and as typer's panel without `--json`.

**Lists.** Every list is made by a `Listing` in `cli/listing.py`, which declares its columns and the JSON record each row becomes, and gives the command a `Shown` of a table and those records. The cells that recur, such as a session's ID, a scope, a machine, or a staffer's tags, are built there, so they look the same in every list and in the pickers. No command builds its own table.

**Completion.** `claudestra install completion` writes the completion script for zsh, bash, or fish to a file of its own and, for zsh and bash, adds one marked line to the shell's startup file to source it.

**Global options.** `--json`, `--yes`, and `--dry-run` are options of `claudestra` itself, kept in `ui.OPTIONS`; no command declares them. The group class adds each to every command as a hidden option, so it may also follow the command's name, and refuses `--json` for a command marked `ui.text_only` (`session attach`, `setup`, `config show`, `help`, `version`).

**One action, or the same action on several things.** `Changes.one` performs one action on one thing, all or nothing: its plan, the question, and the run, checked again inside the lock against the plan shown. `Changes.each` runs one action per thing: it shows every plan and refusal, asks once, then runs each, reporting any refused without stopping the rest. `trash add`, a named `trash purge` and `tags` on several targets use it; `session start`, `stop`, and `restart` do the same in `session.lifecycle` with `Changes.plan` and `Changes.run`, which also orders a restart's stop and start. `restart --outdated` adds every running staffer whose pid file gives a Claude Code version older than the one `claude --version` gives for the claude it would start (`ops/claude_version.py`, versions compared as numbers); their stops, and not those of sessions named, take `--recent-minutes`, through the same check (`ops/common.refuse_if_recent`) as `trash add` and `staff rotate`. `session list` and `session show` mark each running session's version through `listing.claude_version`, against PATH's claude.

**Dependencies.** Typer with rich output and questionary pickers for the command line, PyYAML read through pydantic models, and libtmux, pinned to a minor version since its API still changes. Python is managed with uv.

**Tests** never touch real sessions. The tests that drive tmux use a tmux server of their own and a stand-in for `claude`, and real launches are checked by hand. Before every commit, run `uv run pytest`, `uv run ruff check`, `uv run ruff format`, and `claude plugin test plugin`; CI runs all of them on every push and pull request.

**Releasing.** There is no changelog; the commit history is the record. To release, set the version in `pyproject.toml`, `plugin/.claude-plugin/plugin.json`, and `VERSION` in `plugin/hooks/register.ts`, update the version in the README's install command, commit, and push a tag `v<version>`. The release workflow checks that all three files name the tag's version, runs CI, and creates a GitHub release with generated notes.
