# claudestra: architecture

This document describes how claudestra is built: the facts about Claude Code's files it relies on, its data model, how actions run, the files it keeps, and how the plugin and the CLI talk to each other. See [design.md](design.md) for the principles and permission rules this implements, and [usage.md](usage.md) for the commands. Code comments refer to the sections here by number.

## 1. Overview

claudestra is a Python package with one command, `claudestra`, also installed as `clost`. It reads Claude Code's files directly, since Claude Code has no interface for most of what it needs, and it keeps no database: every command reads the disk again.

The Claude Code plugin in `plugin/` is TypeScript, written against Claude Code's hooks module. When a session starts, it checks that the pinned CLI version is installed. If it is not, by default the plugin installs nothing and shows the `uv tool install` command, because Anthropic's plugin directory does not accept a hook that installs software; with `auto_install` on, it runs the command itself. The command installs from this repository's release, or from the plugin's `source` setting, where a git URL without a version is pinned to the plugin's version. Once the pinned CLI is installed, the plugin runs `claudestra install guard` (§6.5) and `claudestra install completion` (§10) on every start, reminds the user to run `claudestra setup` until they have (§6.6), handles compaction (§6.8), and registers the tools. Each tool, `mcp__claudestra__<name>`, runs the CLI with typed arguments and returns its JSON output or its refusal, so the CLI stays the only implementation and permission rules can allow or deny each tool separately. The command line describes itself as data (`cli/describe.py`: every command, with its arguments and options, read from the app), and `plugin/generate.py` writes that description into the plugin as `hooks/commands.ts`, with the version the plugin pins, which is `pyproject.toml`'s. A tool is built from its command's description, so its flags, types and choices are the command's; `hooks/tools.ts` adds only what the command line cannot say, the tool's name, what the model is told, and which parameters it offers, and a tool that does not fit its command fails as it is built. `generate.py --check`, which the tests run, fails when the file is not what it would write. There is a tool for every command a session may run; the plugin's tests fail on a command that has none and is not named, with the reason, in `tools.ts`'s `ABSENT`. The tools sessions use most are registered with `isDeferred: false`, the rest behind ToolSearch. A command may run for at most ten minutes under the hooks module, so a tool that waits (`session_wait`, `session_compact`, `staff_rotate`, and `session_stop`, which may compact first) gives the CLI a timeout of at most 540 seconds.

The plugin also ships four skills: `claudestra:cli` (the commands and who may run them), `claudestra:sessions` (sessions on disk), `claudestra:coordination` (messaging, briefing, and handing work to other sessions), and `claudestra:fan-outs` (running many subagents on one job). They are separate so that each one loads when its task comes up.

## 2. Rules the code follows

- The caller comes from the process chain (§6.4), never from an argument, and an action takes it from the context.
- Each action declares who may take it, in its own file. `actions/permissions.py` works out relations and refuses with the reason. `ops/` and `runners/` never check who is asking.
- Restricted mode refuses whatever is reserved for the user whenever a Claude process is in the chain.
- Actions read the model and the config from disk, and read them again inside the lock before running (§5).
- The action class tree is at most two levels deep. Shared work goes in `ops/` and `runners/`, not in further base classes.
- Only claudestra writes `trust.yaml` and `staff.d/`.
- A module imports only from the layers below it (§10).
- What crosses a layer is a typed value, and a closed set of words is an enumeration (§4.2).
- A fact about the process lives on the context (§4.1); the environment is read only where such a fact is first learned.
- Each mechanism has one way (§11): an action is constructed directly and run by `perform`, a change is planned and then applied, what is done in parts is undone through the undo stack, a file is read and written through its `ConfigFile`, a question is asked through `cli/prompt/`, and the log is written by `perform`.
- Nothing in `src/` exists for the tests' sake: a test hands the context its stand-ins (§10).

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

Code that does not care whether a session is on the staff finds one with `Session.find(ref)` and, where it matters, checks `on_staff` and fetches the staffer explicitly. Code that needs a staffer asks `Staffer.find(ref)`, which refuses a session that is not on the staff.

claudestra keeps its own state under `$XDG_STATE_HOME/claudestra/`: the log, the lock, backups of what it rewrites, the compaction requests (§6.8), and `metrics.json`, a cache of what `ops/metrics.py` found in each transcript. Transcripts only grow, so a later scan reads only what was appended; one replaced (a new inode, as `session move` writes), shorter, or changed before where the last scan ended is scanned again from the start. It stages transfers under `$XDG_CACHE_HOME/claudestra/`.

### 4.1 The context

There is one `Context` per process, and it is where the process's collaborators are made and kept: Claude Code's files (`ClaudeFS`), this machine, the config (`Trust`), the folders claudestra keeps its own files in (`Paths`), the tmux server (`Tmux`), the way to the other machine (`Transport`), the clock (`Clock`), the lock (`Lock`), the `claude` to run, and where the call came from, which gives the subject, the Claude processes in the chain, and whether the run is restricted. `Context.production` makes the real ones, reading the environment once as it does; a context built by keyword holds whatever it is given, which is how a test hands in a stand-in. Everything else reaches them through `Context.current()`: a fact about the process is never passed along by hand, and a module below the context that needs one takes it as an argument from a caller that has the context. The model is read from disk when asked and read again with `refresh()`, since Claude Code changes those files underneath any copy. `Clock.wait_until` is the only loop that waits for something.

### 4.2 What crosses a layer

What one layer hands another is a typed value, never a sentence to be parsed, a plain dict, or a placeholder for something that is not there yet:

- **Vocabularies.** Every closed set of words is an enumeration in `vocabulary.py`: `Scope`, `Kind` (of caller), `Relation` (of a caller to a session), `Tag`, `ItemState` and `Awaited` (of an open item), `Rest` and `Transfer`, `Outcome` (of a start or a stop, in the log), `Reply` (of the plugin, to a request), `Mark` (of a line of a plan), and `Effort`. Each is a string enumeration, so a file or a JSON record holds the word itself, and the code compares the member.
- **Plans and what was done.** `plan.Plan` is the lines a person is shown, each an `Item` with its `Mark`, and the facts `apply` runs on; two plans are compared to tell whether anything changed between showing and doing. `plan.Did` is the lines an action reports of what it did.
- **What a runner found or did.** A start plans as `Running` or `WouldStart` and ends as `Started`, `Exited` or `Unconfirmed`; a stop plans as `NotHere`, `WouldClear` or `WouldStop` and ends as `Cleared` or `Stopped` (`runners/__init__.py`). Each is a small frozen class, and `sentence()` there words any of them for a person.
- **Launching.** `Launch` is what a runner needs to run a session. `LaunchSettings` (`schema.py`) is the options `claude` is begun with, the model and the effort: a command takes them, a pending rotation keeps them, and a runner passes them on, all as that one value.
- **Files.** What a config file holds is its pydantic model (§6.1), and a line of the log is a `LogEntry` (§5).
- **Refusals.** An action that will not run raises `Refused` with the reason, as a sentence for a person. The refusals that mean something more are its subclasses in `errors.py`: `Unchanged`, for a change already in place, `NoMatch`, for a name that finds no one session, and `NeedsDescription`, for a hire the command line may ask a description for.

## 5. Actions

Every command is an action, with a subject, a verb, and an object. The subject is the caller (§6.4), the verb is the action's class, and the object is a session, a staffer, a trash entry, a machine, or nothing. Each action is its own file under `actions/`, is constructed directly from what the command line gave, and declares:

| | Purpose |
| :--- | :--- |
| `who` | The rule that says who may take it (§6.1). |
| `needs` | The `doctor` checks it depends on (§3), for an action that changes something. |
| `check()` | Is it well formed, and possible now? For example, a name is one line, a folder exists, the session is stopped, and nothing unsent sits in its prompt. |
| `plan()` | What will happen, as a `Plan` (§4.2): the lines a person is shown, each marked as a change, as already in place, or as a note, and the facts `apply` runs on. |
| `apply(plan)` | Do what the plan says, and nothing it does not, and return what was done as a value. |
| `logged(plan, result)` | What its log entry says, where the plan's lines are not enough. |

An action that only reads implements `run()` in place of `plan` and `apply`.

**The pipeline.** `Action.perform` runs every action in the same order:

1. The preamble: this machine matches `trust.yaml`, the config has no errors, `--home`, `--config`, and `$CLAUDESTRA_CONFIG` are honoured only for the user, and the `doctor` checks the action `needs` pass.
2. `check`, `authorize`, and `plan`. Whoever called `perform` is then asked to go ahead with the plan: the command line shows it and stops there for `--dry-run`, asks the user to confirm at a terminal (`-y` skips this), and never asks a session.
3. Inside the lock, read the disk again, run `check`, `authorize`, and `plan` again, and refuse if the plan is not the one that was shown.
4. `apply`, with that plan, then read the disk again for whatever reads next.
5. Write the log entry, unless the plan held no change. A failure in `apply` is logged as failed, and raised.

An action changes this order only through flags, never by defining `perform`. `changes = False`, for reading actions, leaves only `check`, `authorize` and `run`. `locks = False` skips the lock, for `session attach` alone, whose process becomes tmux. `machine_known = False` drops the first part of the preamble for `machine`, which is how a machine gets into `trust.yaml`. `asks_who = False` drops the preamble and `authorize` for `install guard`, which the plugin runs as each session starts, whoever that is. `Action.__init_subclass__` refuses, as its module is imported, an action that defines `perform`, declares no `who`, changes something and declares no `needs`, or sets `reversible` without an `undo()`.

**The lock** (`lock.py`) is one file lock for the machine, in claudestra's state folder, with a note beside it of who holds it. A second claudestra that wants to change something waits up to five seconds for it, and is then refused, naming the holder.

**The log.** `perform` is the only caller of `ops/common.write_log`. An entry is a `LogEntry`: when, who, the action's verb, the session or trash entry it was done to, a sentence of detail, and for a start or a stop, how it ended. Each line of the log is one entry as JSON, and `log` and `staff history list` read it back through the same model.

**Steps.** An action made of several pieces of work runs them as steps (`actions/steps.py`). A `Step` says what it will do (`plan`) and does it (`apply`); it has no verb and no rule of its own, since it is taken under its action's rule. `Part` is a step that is another action, authorized by that action's own rule before any step runs. `Steps` runs them in order, each checked and planned just before it runs, since an earlier step changes what a later one finds; it stops at the first failure, and then takes its closing parts (such as stopping what it started). A step that waits on another process, such as a session coming up or a staffer's records turn, is marked `waits`: it runs with the lock let go, so that nothing else on the machine is held up and the session waited on may run claudestra itself, and the disk is read again once the lock is retaken. A start is launching, then coming up; a start that carries out a rotation puts the taking over first; a stop is the records turn or the compaction, then the halt; a compaction is the asking, then its waits (§6.8).

**Undoing.** What an action has done so far is put back through one undo stack, `ops/common.Undo`, a `contextlib.ExitStack`. As each step is done it pushes what would put it back: a file's text before a change, a move the other way, or, for a `Part` whose action is `reversible`, that action's `undo()`. Used as a context, the stack keeps what was done where the action ends well, and where it fails puts everything back, newest first, every one tried, before the failure goes on; whatever could not be put back is said with it. So `session spawn --staff` takes its hire back if the session does not come up, a rotation that does not start stays pending, `audit --fix` and `config migrate` are all or nothing, and a transfer that fails takes back what arrived, on both machines. An action that leaves what was done in place, as a compaction does, says how far it got. The same action on several things, such as `trash add` or `session stop` given several sessions, is not one action: each is its own, done or refused on its own (design.md §2).

**Spawning.** claudestra chooses the new session's ID and passes it with `--session-id`, so the session can be named and reached from the start. It starts the session in the user's default permission mode, never the spawner's. With `--staff`, it hires the session before starting it, and takes the hire back if the session fails to start or exits at once.

**Typing and renaming.** `type` refuses a session that is mid-turn, or whose prompt holds unsent text. A running Claude Code appends its own title records, and the last one wins, so `rename` of a running session types `/rename` into its window and waits for `custom-title.json` to show the new name, instead of writing the files. A session running outside claudestra's tmux cannot be renamed this way, and is refused.

**The audit** reports each kind of problem as its own class in `audit_errors.py`: forks, subagent copies, links, broken redirects, a session filed under two slugs, two runs of one session, orphaned stores, empty project folders, stale pid files and keys, orphaned jobs, slugs several known folders share, stale project entries, and staffers whose staff file name differs from their session's title. The findings are data; `actions/fix_audit.FIXES` gives, for each kind claudestra can fix safely, the action that fixes one. `audit --fix` collects those, authorizes each as its own action, runs the ones the caller may take as parts of one action, all or nothing, and reports the rest with the reason. One fix brings a staff file's name into line with its session's title, as after `/rename` typed inside the session. The other removes a project folder under `~/.claude/projects/` that holds nothing at all, as a move, a trash or a send leaves once it has taken a session's files away; a project folder with no sessions that still holds something is reported and left. The removal is an `rmdir`, which refuses a folder that holds anything, so it deletes nothing; it leaves the folder of a session that runs, which may not have written its transcript yet; and undoing it makes the folder again. A folder mismatch is reported and never fixed automatically, since following it could widen a manager's reach.

**Restricted mode** is decided in `context.py` from the Claude processes in the chain, and claudestra prints them on stderr before anything else.

## 6. Config and trust

### 6.1 `trust.yaml` and the permission rules

`trust.yaml` is one file for all of the user's machines, since sessions move between them. Only claudestra's commands write it (`staff scope`, `staff autostart`, `tags`, `machine`, `permissions`, `config migrate`), in claudestra's own layout: machines first, then sessions, each session ID followed by a generated comment with its current name, then the permissions, under generated comments that say what the section means and what each rule in it covers. The comments are written afresh on every change, so one written by hand does not survive the next.

```yaml
version: 3                # the layout, below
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
  <command>:
    allow: [<relation or kind>]
    deny: [<relation or kind>]
    cases:                 # the cases of the command with a rule of their own, by name
      <case>:
        allow: [<relation or kind>]
        deny: [<relation or kind>]
```

**Versions.** Every config file has a layout version, written as `version` (a file without one is version 1): `trust.yaml` is at version 3, `preferences.yaml` at 3, the staff files, the open-items files and a trash entry's manifest at 1. `layouts.py` holds each kind's current version and its steps, each a function taking the file as plain data from version N to N+1 and saying what it changed. `trust.yaml`'s version 1 wrote `protected` as a plain list of folders and named actions in `permissions` by version 1's names (`start` for `session start`, `trust grant` and `trust revoke` for `staff scope`, and so on); `preferences.yaml`'s version 1 had `compact-before-stop` and `compact-at`, which are retired, and lacks the preferences version 2 added, which a release reading only version 1 would drop the next time it wrote the file. Version 2 called `compact-when` `compact-at-stop`. `trust.yaml`'s version 2 wrote a case of a command with a rule of its own as a key of its own beside the commands, by a phrase (`rotate a staffer in trust.yaml`, `purge moved copies`, `restore a specialist`), where version 3 holds it under its command's `cases`, by the case's name. claudestra reads an older file by applying the steps in memory, so the rest of the code, and `schema.py`, read only the current layout. A file is written only in the current layout, so a change to a file in an older one is refused, by the one check in `ConfigFile` (below). `config migrate`, the user's at a terminal, writes every older file out at its current version, all of them or none, and the CLI offers it on the user's first terminal command after an update. A file newer than this claudestra is refused, asking the user to update; `preferences set` leaves such a file alone rather than putting it aside as unreadable. Dropping support for an old version, its reading and its step, is the user's decision when a release does it.

**Machines' records.** The config folder is shared between the user's machines, which may run different releases. So each machine keeps `machines.d/<hostname>.yaml` in it, written by that machine alone, as open-items files are: its claudestra version and the newest layout of each kind it reads. Every command rewrites it when it differs, and only then. `config migrate` refuses a step whose layout another machine in `trust.yaml` cannot read by its record, naming the machine; a machine with no record counts as reading version 1 of each kind. `doctor`'s `config-sync` check warns while another machine has left no record, which means it has not run a recent claudestra or the folder is not synced.

**One way to read and write each kind.** A kind of file is declared once, in `config.py`, as a `ConfigFile` (`config_file.py`): its layout, the pydantic model of what it holds (`schema.py`), its header, the wording of its failures, and what a failure costs. The kinds are `TRUST`, `STAFF`, `PREFERENCES`, `OPEN_ITEMS`, and `MANIFEST`, a trash entry's manifest, which is JSON and lives beside what was trashed. Everything that reads or writes a file goes through its kind, so the rest of the code holds the model and never the plain data:

- `read` parses the file, brings an older layout to the current one in memory, and validates it into the model. Where an entry fails, claudestra reports it in its own words for that part of the file, with the field and the reason, drops the entry, and reads the rest again, so one bad entry never costs the others; a kind declared `whole` (the open-items files, a manifest) loses the file instead. `config check` lists what was dropped.
- `write` and `change` refuse a file in any layout but the current one, in one check, and a file that does not read whole, unless the kind `mends` (`preferences.yaml`, where a value that does not read is as good as not chosen). What is about to be written is read back first, and must read as intended; the file is then replaced atomically.
- `change` applies an edit, a function from the model to the new one, and returns the file's text before; `restore` puts that text back. An action that changes a file as one part of several pushes that `restore` onto its undo stack (§5).
- `migrate` writes the file afresh in the current layout, and is the one writer that may replace an older layout.

A scope belongs to a staffer: `staff scope` refuses a session that is not on the staff, and a scope whose session is neither on the staff nor dismissed is a config error. A dismissed staffer's scope stays in the file, but nobody holds it until the staffer is rehired.

Each action declares its rule as `who`, using one of the classes from `actions/permissions.py`:

- `Relations`: the subject's relations to the session the action acts on;
- `ByFolder`: for a session that is not on the staff where the action is asked, the relation the subject would have to it as a specialist in a folder the action names; `ToFolder`, for hiring, is the same with the folder the session will work in;
- `Kinds`: the kinds of subject allowed, for an action whose object is not a session;
- `Anyone`: for reading actions; for `audit --fix`, whose fixes are authorized as their own actions; and for the actions that only add or lose nothing: `install guard`, `install completion`, and `remove-empty-project-folder`, which `audit --fix` takes to remove a project folder that holds nothing.

An action can also declare `cases`: a `CaseRule` is a rule the action applies in place of `who` in one case of its command, a `Case` in `vocabulary.py`, with a named function as the condition that says when. Rotating a staffer that has a scope is one, `staff rotate (scoped staffer)`. A rule is named by a `RuleName`, whose text, the command with the case after it in brackets, is built in that one place and is what refusals, the log, `permissions list --json` and `permissions edit` show; `trust.yaml` holds a case under its command's `cases`. `Action.authorize` applies the first case whose condition holds, and otherwise `who`. An action that changes nothing has a rule too where it refuses someone: `UseClaude`, the `--claude` option, which only you and the login unit may give. `matrix()` collects every rule, `claudestra permissions list` prints it, and `tests/test_design.py` checks design.md's tables against it. Each rule lists what the config may add to it (`grantable`), and `effective()` applies the overrides from `trust.yaml`; `claudestra config check` reports an override it cannot apply, which is ignored.

The decision is apart from its enforcement. `permissions.py` works out the subject's relation to a session and whether a rule allows it, and refuses with the reason; `Action.perform` is the one place that asks. `ops/` and `runners/` never check who is asking.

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
  session: <the ID of the session it begins>
  model: <the model the new session runs on; only if given>
  effort: <how hard it thinks; only if given>
```

- `staff hire` writes a staff file with a header saying claudestra wrote it, and `session rename`, `session move`, `session send`, `session fetch`, `fix-name`, `staff describe`, and `staff local-folder` change it. `claudestra config check` warns about a staff file claudestra did not write; a change to one keeps its own comment lines, and `config migrate` rewrites it under claudestra's header.
- Dismissing moves the staff file to `staff-dismissed.d/` unchanged. The session and any scope it holds are untouched. Hiring a dismissed session moves the file back, with any new values written over it, and the scope comes back with it.
- `staff rotate` refuses a running staffer, and on a stopped one only writes `pending_rotation`, which `--cancel` removes; an older claudestra ignores the key. The ID of the new session is chosen then, so that every plan names the same one. The staffer's next `session start` (which `restart` and `autostart` go through) carries the rotation out instead of resuming it, under the start's own rule, since who may rotate was settled when it was logged: it moves the staff file to the new session's ID, adding the old session to its history and dropping `pending_rotation`, and moves the scope and any autostart entries in `trust.yaml` to the new ID. Managers are worked out from folders, so a rotated manager's staffers follow it with nothing rewritten. The new session starts in the staffer's folder with an opening prompt written from its staff file, followed by the brief. An old session with a transcript on this machine goes to the trash. If the new session does not start, all of it is undone and the rotation stays pending.
- A session ID resolves to the staffer whose staff file names it, either as its current session or in its history, so an ID written before a rotation, in an open item or anywhere else, still reaches the staffer. `staff history list` combines the history with the staffer's hires, dismissals, renames, and descriptions from claudestra's log, which each machine keeps separately. Dismissals and rehires are not recorded in the staff file, since they do not change the session ID.
- A staffer's folder must be exactly the folder its session is filed under, with redirects followed, since resuming from any other folder forks the session (§3). Where the transcript records the folder the session started in, it must be that very folder, since folders can share a slug. Folders are compared by exact slug, `claudestra config check` reports a mismatch as an error, and `start` refuses it.
- `autostart` in `trust.yaml` decides whether a staffer starts at login, and an `autostart` key in a staff file is an error.

### 6.3 Tags

A tagged folder covers a session if the session's folder is inside it, or if the session's slug equals the folder's slug or begins with it followed by `-`. Both tests apply, so a folder that only shares a slug cannot slip past, and the slug test errs towards covering more. `Trust.tags` gives a session's tags: its own, from `sessions`, and those of every tagged folder covering it, on this machine or, for a fetch, on the other one. The checks sit where each operation is decided: `ops/move.plan` (`folder-bound`), `ops/transfer` (`machine-bound`, `folder-bound`), the `trash` and `rotate` actions (`no-trash`), `ops/trash.purgeable` (`no-purge`). A trash entry's manifest records the session's tags when it was trashed, so `no-purge` holds after its folder is gone; the copy a send or a fetch leaves behind carries none, since its conversation lives on at the destination. `send` also requires the user to type the session's full ID, since what a transcript read is not visible from its folder.

### 6.4 Identifying the caller

`proctree.py` walks the caller's process chain and finds every Claude process in it, by executable or command name `claude`, or by a live session file naming the process, and maps each one to its session through its pid file. The nearest Claude process is the subject: its session, with the scope `trust.yaml` gives it while it is on the staff. claudestra refuses a Claude process with no matching session file, a process with Claude Code's environment variables but no Claude process above it, and a process with no terminal. With no Claude process in the chain, the subject is the user, at a terminal. The login unit is recognised by its systemd invocation ID and its own cgroup, which a `systemd-run` started by a session cannot fake.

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

Tables show the last eight characters of a ULID, since the first ones encode the time it was made, and commands accept the full ULID or a unique ending of six or more characters. `reassign` works on this machine only, since the other machine may not accept connections; an item for a manager there is deleted here and added there by hand. `staff rotate` takes a manager's items with it. An open-items file that does not read costs only its own manager's items, and `config check` reports it. `audit` reports items nobody keeps: those of a manager that is off the staff, holds no scope, or whose conversation is gone, and items held by or waiting on a staffer no longer on the staff.

### 6.8 Compaction

The plugin handles compaction for staffers so that their records are up to date before the conversation is compacted (see usage.md for the behaviour). It never compacts on its own: Claude Code's automatic compaction keeps a busy staffer's context in bounds. `plugin/hooks/compact.ts` holds the logic, separate from Claude Code's API so tests can stand in for it, and `plugin/hooks/register.ts` connects it to the `session.compact` and `turn.complete` hooks.

The plugin cannot tell an automatic compaction that can wait from one that cannot, because Claude Code reports its threshold, idle compaction, and a prompt that is already too long as the same trigger. It therefore never holds an automatic compaction, and instead adds a note at 90% of the automatic point. Claude Code also does not report a compaction the plugin started back to the plugin, so the plugin resets its own state after one.

`session compact` reaches a running session through the plugin when the plugin is loaded there, and otherwise types `/compact` into the session, which needs it running in claudestra's tmux. The two communicate through files in `compact/` in claudestra's state folder, each one message of a protocol that `ops/compact.py` defines once, as pydantic models; the plugin's types for them, `plugin/hooks/protocol.ts`, are written from those models by `plugin/generate.py`. Every message carries the protocol's number, `PROTOCOL`, which goes up with any change the other side must know of. The plugin takes only requests of its own protocol. claudestra also reads the plugin's messages in the first format, which names no protocol and is what the plugins of releases 0.5.2 to 0.6.2 write: it brings each to the current protocol as it reads it, in one function (`_current`), and refuses any other:

- the plugin writes `<session>.plugin.json` (`Marker`), naming the session's pid and the plugin's version, once the pinned claudestra is installed;
- claudestra writes `<session>.request.json` (`Request`), with an id, the instructions, whether to update the records first, whether to compact however small the context, who asked, and `compact: false`, which asks for the records turn alone, which `session stop` asks of every running staffer before it stops it;
- the plugin checks for a request every five seconds and answers in `<session>.answer.json` (`Answer`), under the same id, with either `compacting` or the reason it will not. To the records turn alone it answers `recording`, then `recorded` once the turn ends (or `skipped`, if it was interrupted), after which `session stop` waits for the session to settle and stops it.

A plugin whose marker is missing, or is of a protocol claudestra does not read, counts as not loaded: the session is compacted by typing `/compact`, and a staffer is stopped without the records turn, which the stop says. A restart of the session, which loads the plugin that goes with the installed claudestra, puts it right.

If no answer arrives within 30 seconds, claudestra withdraws the request and types `/compact` instead. The plugin cannot delete files, so claudestra prunes the folder whenever it asks, removing markers whose process is gone and answers older than a day. The asking and each wait are steps (§5): a step that waits runs with the lock let go, since the session may run claudestra while it updates its records. A stopped session is resumed in claudestra's tmux, compacted without the records turn regardless of its size, and stopped again.

## 7. Runners

- **tmux** (`runners/tmux.py`): one tmux session, `claudestra`, with one window per session it runs. The window shows the session's name and is found by its session ID, stored in the window option `@claudestra_session`, so a rename never loses it (renaming a running session renames its window too). A runner receives only what it needs (`Launch`: the ID, the name, the folder, and for a session it begins, its first prompt and its launch settings). A staffer runs under its name on the staff, from the folder its staff file gives, and any other session under its title, from the folder it is filed under. Remote Control is turned on with the same name. `remain-on-exit` is set before the session starts, so a session that exits at once leaves its window for `attach`. No Claude Code environment variable reaches the window, either from the caller or from a tmux server someone else started, and its `PATH` puts the folders of `claude` and `claudestra` first, so a session the login unit starts can call both. A start is in two parts, so that the wait between them holds no lock (§5): `launch` opens the window, and `started` waits for the run's session file and reports its pid. `stop` sends two Ctrl-Cs, then SIGTERM, and refuses a session mid-turn without `--force`. Each says what it would do (`plan_start`, `plan_stop`) and what it did as a value (§4.2), which the command line turns into a sentence.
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

**Trash.** `trash` moves every store of a session into claudestra's trash with a manifest, `restore` puts it back exactly, and only `purge` deletes. `trash` refuses a running session, including one that is open but idle, since such a session writes a stub back when it exits once its files are gone, and the stub then appears as a duplicate. A crash leaves no session file, so `trash` also refuses a session written in the last few minutes. It refuses a staffer, which must be dismissed first, and refuses anyone but the user a session tagged `no-trash`. When `session send` or `session fetch` moves a session, the copy left behind goes to that machine's trash with a manifest recording the destination (`moved_to`) and the command that moved it (`moved_by`), so `purge --moved` or `--moved-to HOST` can remove only those copies. A bulk purge skips entries tagged `no-purge`.

**Forks.** A fork is a session whose transcript begins with a copy of another's: from `--fork-session`, a resume that branched, or the same session resumed in two places at once. The copied records keep their `uuid`, so two transcripts that share any `uuid` are copies of one history. `audit forks` groups them, and for each copy counts the records no other copy has and, among those, the prompts the user typed. A copy with no prompts of its own is contained in the others and is redundant. A copy with prompts of its own holds history the others lack, and the user decides which to keep. The check is per machine, since transcripts are not synced.

**Linked subagent transcripts.** A session continued into a new one may read some subagent transcripts through symlinks to the files under the old session, so two sessions share one file. Following the links makes them look like identical copies, and removing one copy leaves the links dangling. claudestra therefore compares with `lstat`, and `trash`, `move`, and `send` refuse either session until the user decides which one owns the file. `audit links` lists them.

## 10. The package

```
claudestra/
  README.md, AGENTS.md, SECURITY.md, LICENSE, NOTICE
  docs/                 usage.md, design.md, architecture.md, privacy.md
  pyproject.toml, uv.lock
  .agents/skills/       how each kind of change to claudestra is made, a skill each
  src/claudestra/
    errors.py           Refused, and the refusals with a meaning of their own (Unchanged, NoMatch)
    vocabulary.py       every closed set of words, an enumeration each
    portable.py         what both machines do, standard library only, shipped to the other machine
    remote_helper.py    the other machine's side of send and fetch
    clock.py            the time, and the one loop that waits for something
    versions.py         comparing versions
    typer_internals.py  the only module that imports typer's private parts
    claude_fs.py        read-only readers of Claude Code's files; the only module that knows the format
    paths.py            where claudestra keeps its own files
    lock.py             the machine's lock
    plan.py             Plan, Item and Did: what an action will do and what it did, as data
    layouts.py          each kind of config file's version and the steps between versions
    schema.py           pydantic models of the files claudestra keeps
    audit_errors.py     what the audit finds, one class per kind of problem
    config_file.py      ConfigFile: reading, writing, versioning and changing a kind of file
    preferences.py      the preferences there are, and what each takes
    trust.py            Trust: the config as the rest of the code asks it
    proctree.py         the process chain and the Claude processes in it
    config.py           each kind of file declared, and the reading of the config folder
    model.py            the records read from disk; alias resolution
    caller.py           who is calling
    transport.py        reaching the other machine
    runners/            the tmux runner, Launch, and what a start or a stop found or did
    context.py          the one context per process
    session.py          Session and Staffer
    ops/                the work on files, with no permission checks of their own
    checks.py           claudestra doctor
    actions/            one file per action; base.py holds Action, SessionAction and ReadOnlyAction,
                        steps.py the steps an action is made of, permissions.py the relations and the rules
    cli/                the command line: base.py holds the app, its global options and the groups; a module
                        per group (session.py, staff.py, tags.py, …) and top.py for the commands about
                        claudestra itself, the machine or the caller; state.py holds one run's options and
                        who answers its questions, select.py finds the object, prompt/ asks every question,
                        output.py prints what each command returns, listing.py makes lists, describe.py
                        describes the command line as data
  plugin/               the Claude Code plugin: hooks/ (TypeScript), skills/, tests/, and generate.py, which
                        writes what the plugin holds of the command line
  tests/                against fixture homes, a fake /proc, a stand-in for the other machine and for claude
```

**Layers.** The modules under `src/claudestra/` are listed above lowest first, and a module imports only from those above it in the list: `errors`, `vocabulary` and `portable` import nothing of claudestra's, and `cli` is imported by nothing. `[tool.importlinter]` in `pyproject.toml` gives the order exactly, with the modules that share a layer, and `uv run lint-imports` fails on an import that goes the other way. It holds three more rules: `ops/` and `runners/` import neither `actions/` nor `cli/`; `portable.py` and `remote_helper.py` import the standard library alone, since they run on the other machine as one script; and Textual is imported only under `cli/prompt/`. Imports are at the top of a file; `tests/test_design.py` lists the three that are not, with the reason for each.

**Selecting objects.** Every argument that names a session, staffer, trash entry, machine, folder, or choice goes through `cli/select.py`. A command declares a parameter as `Annotated[str | None, X.argument]`, where `X` is a selector, and asks `X.get(value)` for the object. A value given on the command line is used as given. A value left out at a terminal is picked from a table the command narrows by declaring what it allows (`where(staff=False)`, `running=False`, `scoped=True`, a staffer `on` a machine, and, for the tags picker, each target's current tags ticked). A value left out with no terminal, as when a session runs claudestra, makes the command refuse and name what to give. No command builds its own picker.

**Asking.** Every question is asked through `cli/prompt/`: `select`, `select_many`, `switches`, `confirm`, `text` and `path`. It is the one place that decides whether a person is there to ask, and the only code that imports a library that draws a question: `rich.prompt` for a yes or no and for typed text, and Textual, loaded only once there is something to show, for the lists (`pickers.py`), the table of switches (`tables.py`) and the folder picker (`folders.py`). Off a terminal nothing is asked, and a question that stands for a value refuses, naming what to give. A question left unanswered ends the command with status 130, having changed nothing. Who answers is the run's `Prompter`, held with the run's options in `cli/state.Cli`: the terminal, or in a test, the answers the test scripted.

**Output.** Every command returns its result, and the app's result callback prints it through `cli/output.py`, as text at a terminal or as JSON with `--json`, so no command prints its own JSON. A reading command returns a `Shown`, its record and how it reads at a terminal, with the exit status it ends with. A changing command returns its `Changes`: one entry for each thing it acted on, with its plan, whether it ran, the lines it reported and what its run returned, or why it was refused. A command that reads something first and then changes something gives what it read to its `Changes`, which shows it at once and keeps its record beside the changes: `audit --fix` as `findings`, and `doctor`, when it offers to turn Remote Control on, as `checks`. Text meant to be pasted or sourced, `install guard --managed`'s drop-in and `install completion --print`'s script, is a `Verbatim`: printed as it is, and under `--json` the text under one key (`drop_in`, `script`). At a terminal a change is printed as it happens, since it may take a while and asks before it runs; with `--json` nothing is printed until the record, `{"dry_run": …, "changes": […]}`, and at a terminal a change then needs `--yes`, since its plan is not shown. A refusal of the action is part of the record and makes the command exit 1. A change that is in place already (an autostart already off, a permission already allowed, a tag already there) is not a refusal: the action raises `Unchanged`, a kind of `Refused`, and the record gives it as `unchanged`, printed as "nothing to change", exiting 0; an error that ends the command before it has a result, such as a session that cannot be found, goes through `ui.fail`, as JSON on standard error under `--json`. So does a usage error, an option, argument or value the command line rejects: `cli/base.Group` catches it wherever it is raised and gives it as `{"error": "usage: …"}`, exiting 2 as typer does, and as typer's panel without `--json`.

**Lists.** Every list is made by a `Listing` in `cli/listing.py`, which declares its columns and the JSON record each row becomes, and gives the command a `Shown` of a table and those records. The columns of each kind of thing that is both listed and picked (a session, a staffer, a trash entry, an open item, a machine, a tagged folder or session) are declared once there, and a picker in `cli/select.py` shows those of them its `columns` name (`listing.picked`). The cells that recur, such as a session's ID, a scope, a machine, or a staffer's tags, are built there too, and so is `staff list --tree`'s tree (`listing.tree`), so each looks the same in every list and in the pickers. No command builds its own table.

**Completion.** `claudestra install completion` writes the completion script for zsh, bash, or fish to a file of its own and, for zsh and bash, adds one marked line to the shell's startup file to source it.

**Global options.** `--json`, `--yes`, and `--dry-run` are options of `claudestra` itself, named in `cli/base.GLOBAL_FLAGS` and held for the run in `cli/state.Cli`; no command declares them. The group class adds each to every command as a hidden option, so it may also follow the command's name, and refuses `--json` for a command marked `ui.text_only` (`session attach`, `setup`, `config show`, `help`, `version`). A dry run is the command line's affair: it shows each plan and stops, and nothing below `cli/` is told of it.

**One action, or the same action on several things.** `Changes.one` performs one action on one thing, all or nothing: its plan, the question, and the run, checked again inside the lock against the plan shown. `Changes.offer` is `one` for an action a command offers rather than one it was asked for: `setup`'s steps, the migration of an older config before a command runs (shown on standard error), and `doctor`'s Remote Control. A no at the terminal passes it over without ending the command, `--yes` takes it (but not the migration before a command or `doctor`'s Remote Control, which pass `yes_takes=False`, since that `--yes` was given to something else), a dry run stops at its plan, and with no one to ask (`output.offering`) it is not taken. `Changes.each` runs one action per thing: it shows every plan and refusal, asks once, then runs each, reporting any refused without stopping the rest. `trash add`, a named `trash purge` and `tags` on several targets use it; `session start`, `stop`, and `restart` do the same in `session.lifecycle` with `Changes.plan` and `Changes.run`, which also orders a restart's stop and start. `restart --outdated` adds every running staffer whose pid file gives a Claude Code version older than the one `claude --version` gives for the claude it would start and that the caller may both stop and start, by their rules (`actions/session_start.outdated_staffers`; `ops/claude_version.py`, versions compared by `versions.py`, which uses `packaging`); their stops, and not those of sessions named, take `--recent-minutes`, through the same check (`ops/common.refuse_if_recent`) as `trash add` and `staff rotate`. `session list` and `session show` mark each running session's version through `listing.claude_version`, against PATH's claude.

**Dependencies.** Typer for the command line, with rich for its output and Textual for its pickers; PyYAML read through pydantic models; filelock for the lock; and packaging for comparing versions. tmux is run as a program. Each is given as a range in `pyproject.toml`, with `uv.lock` committed, and Python is managed with uv. `portable.py` and `remote_helper.py` use none of them.

**Tests** never touch real sessions. Each test builds its own world (`Home` in `tests/conftest.py`): a home folder with Claude Code's files, a config folder, a tmux server on a socket of its own, a stand-in for `claude` and for the other machine, a clock on which waits are short, and whoever is calling. It builds the context from them, so a test passes the code the same adapters production does and reaches into no module to replace a part of it; `tests/test_design.py` lists the few replacements that remain, with the reason for each. What the changing commands print, as text and as `--json`, is held to the files in `tests/golden/`; `pytest --write-golden` writes them again for a change of output that is meant. Real launches are checked by hand.

Before every commit, run:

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

CI runs all of them on every push and pull request, then builds the package, installs it into an environment with nothing else and runs `claudestra --version`.

**Releasing.** There is no changelog; the commit history is the record. The version is the one in `pyproject.toml`. To release, set it there, run `uv lock` and `uv run python plugin/generate.py`, which writes it into the plugin's `hooks/commands.ts`, set it in `plugin/.claude-plugin/plugin.json` and in the README's install command, both of which `tests/test_plugin.py` holds to it, commit, and push a tag `v<version>`. The release workflow checks that the tag is the version in `pyproject.toml`, runs CI, and creates a GitHub release with generated notes.

## 11. Patterns

Each mechanism here is a standard one, used in one way throughout. Before a new mechanism is written, the pattern it would be is named, and the one already here, or an established library, is used.

| Concern | Pattern | Where |
| :--- | :--- | :--- |
| A change | Command, run by a template method: one fixed order, varied only by flags | `actions/base.Action.perform` (§5) |
| What a process works with | Composition root, with ports and adapters for what is outside it | `context.Context`; `ClaudeFS`, `Tmux`, `Transport`, `Clock`, `Lock`, `Paths` (§4.1) |
| Who may do what | Relationship-based access control, with the decision apart from its enforcement | `actions/permissions.py` decides; `perform` enforces (§6.1) |
| A change of several parts | Compensating actions on one undo stack | `ops/common.Undo`, a `contextlib.ExitStack`; `actions/steps.py` (§5) |
| Showing before doing | Plan, then apply: what runs is the plan that was shown | `plan.Plan`; `Action.plan` and `apply` (§5) |
| What a piece of work found or did | Result type: a tagged union of small frozen classes | `runners/__init__.py`, `plan.Did` (§4.2) |
| A file claudestra keeps | Repository per kind, parsed into a model on reading, with migrations as ordered steps | `config_file.ConfigFile`, `config.py`, `layouts.py` (§6.1) |
| What was done | Audit trail of structured events, written in one place | `ops/common.LogEntry`, `write_log`, called by `perform` (§5) |
| A closed set of words | Enumeration | `vocabulary.py` (§4.2) |
| The command line | Thin adapter, with presentation apart from logic | `cli/`: `select.py`, `prompt/`, `output.py`, `listing.py` (§10) |
| Two programs that must agree | The interface described once, the other side generated from it and checked; a versioned message protocol | `cli/describe.py`, `plugin/generate.py`; `ops/compact.py` (§1, §6.8) |
| A solved problem | The library that solves it | `packaging` for versions, `filelock` for the lock, pydantic for parsing, Textual for pickers |
| A test's world | Builders and fakes handed in as adapters, in place of patches | `tests/conftest.py`: `Home`, `Scripted`, `Brisk`, `LocalTransport` (§10) |
