# claudestra: design

This document explains what claudestra does, the rules it enforces, and what it deliberately does not do, so you can decide whether it fits the way you work with Claude Code. See the [README](../README.md) to get started, [usage.md](usage.md) for the full command reference, and [architecture.md](architecture.md) for implementation details.

## 1. Overview

claudestra runs Claude Code sessions as a long-lived staff, on one or more machines, with some sessions managing others within limits you set. It tracks every session on each machine, starts and stops sessions in its own tmux session with Remote Control on, moves sessions between folders and machines, finds forks and stale state, and moves sessions to a trash instead of deleting them.

It consists of a command-line tool, `claudestra` (also installed as `clost`), and a Claude Code plugin. The plugin keeps the tool installed at a pinned version, keeps claudestra's guard in place (§5), handles compaction for staffers, exposes common commands as tools, and ships skills that teach sessions to use claudestra and to work with each other.

| Term | Meaning |
| :--- | :--- |
| user | You, the owner of the machines and sessions, at a terminal. |
| session | Any Claude Code session. |
| staffer | A session on the staff. Its staff file records its name, its working folder on each machine, and a description of its work. |
| scope | Authority you grant a staffer: `device` or `folder`. |
| manager | A staffer with folder scope. It manages the specialists whose folders lie inside its own. |
| device scope | A staffer with device scope. It is the machine's top manager, reporting to you. |
| specialist | A staffer with no scope. |

## 2. Principles

- **claudestra prevents mistakes, but it is not a security boundary.** Every session runs under your Unix account and can edit any file or run `claude` directly. claudestra makes the safe path the easy one, refuses operations that would break a session, and logs everything it changes. Use Claude Code's permission rules and sandbox to contain sessions; claudestra cannot stop a session you run with permissions bypassed.
- claudestra never overrides a permission decision. A session can run a claudestra command only if your Claude Code settings allow it, and claudestra's own checks can only narrow that permission further. It never treats anything it reads from a session, a staff file, or a transcript as your approval.
- claudestra identifies the caller from the process chain, not from command-line arguments. A session cannot pass itself off as another session, and a session acting on another's behalf acts with its own permissions.
- If any Claude process is in the calling chain, claudestra runs in restricted mode and refuses every action reserved for you, regardless of who the caller appears to be.
- A session cannot act on itself, except to update its own name, description, and staff history, and, for a manager, its own open items.
- One action on one thing happens in full or not at all. If any part of it is refused, such as a tag that `--set` would remove, the whole action is refused, and one that fails partway through is undone where it can be. The same action applied to several things, such as stopping several sessions, is a separate action on each: claudestra does the ones it may, and says which it refused and why.
- Only `purge` deletes anything, and by default only you can run it. Removing a session moves it to claudestra's trash, and you can restore it exactly as it was. `audit --fix` removes a project folder of Claude Code's only while it is empty: such a folder holds nothing to delete.
- Each session's conversation lives under one folder on one machine. A second copy is a fork, and no claudestra operation creates one.
- claudestra has no database. It reads Claude Code's files on every command and reads them again just before making a change.
- Claude Code's file format is internal and can change with any release. claudestra checks every fact it relies on, on the machine where it runs (`claudestra doctor`), and refuses to run a command whose checks fail.

## 3. The chain of command

- You can do anything. By default, only you can grant or revoke scopes, purge the trash, move sessions between machines, attach to claudestra's tmux session, install the login unit, or turn Remote Control on. You can delegate some of these to a device scope (§4).
- A manager runs its specialists. It can start, stop, compact, rename, and type into them, hire and dismiss specialists in its folder, and start new sessions there. A manager's folder counts only if its own session is filed and running there, so editing a staff file cannot extend its reach.
- A device scope runs the machine. It can start, stop, compact, and move managers, and run any specialist that no manager covers. It can start a new session in any folder no manager covers; for a folder a manager covers, it asks that manager to start the session.
- A staffer answers to the machine it lives on: the one holding its transcript, or for a session just spawned and not yet filed, the one machine its staff file names. A folder on another machine (`staff local-folder assign`) lets it be listed, moved or fetched there, but puts it under no one there: its managers and its device scope are those of the machine it lives on, and the other machine's device scope can only give it a folder there or take that folder away.
- The login unit can only start the machine's autostart staffers at login.
- A specialist cannot run other sessions. It reports to its manager.

Reading a session's conversation through claudestra, with `summary` or `peek`, follows the same chain: you, the session itself, anyone above it, and its peers can read it. A specialist's peers are the other specialists under the same manager, a manager's are the other managers on its machine, and a device scope's are the other machines' device scopes. Only you and the device scope can read a session that is not on the staff. This limits what claudestra itself hands out; a session can still open a transcript file directly.

A staffer outlasts its sessions through its records, not its conversation. Stopping a running staffer first gives it a turn in which it brings its records up to date, and compacting it is a choice made at the stop (`--compact`, or your `compact-when` preference), never a default. claudestra never rotates a staffer on its own: a manager stops it, then logs a rotation, which the staffer's next start carries out. When to rotate rather than resume is your `rotate-when` preference, and anything else about stopping, compacting and rotating is your `lifecycle`.

When a session starts a new session, claudestra adds the new one to the staff along with its brief, so the starting session can manage it. Only you can start a session that is not on the staff. New sessions always start in your default permission mode, not in the mode of the session that started them, so a session running with permissions bypassed cannot pass that on.

## 4. Permissions

Each action has a single rule, and is named as its command is typed. Run `claudestra permissions list` to see the current rules. A test checks the tables below against the code.

Relations, where D stands for a device scope:

| Column | Caller | Session |
| :--- | :--- | :--- |
| User | you, with no Claude process in the chain | any |
| Manager | a manager | a specialist it manages |
| D: manager | a device scope | a manager |
| D: unmanaged | a device scope | a specialist no manager covers |
| D: managed | a device scope | a specialist under a manager |
| D: device | a device scope | another device scope |
| D: visitor | a device scope | a staffer that lives on another machine |
| D: off staff | a device scope | a session not on the staff |
| Login | the login unit | an autostart staffer on this machine |

The D: manager, D: unmanaged, D: managed and D: device relations hold only over a staffer that lives on the device scope's own machine (§3); over a staffer that lives elsewhere, with a folder here or not, a device scope's relation is D: visitor.

**Actions on a session:**

| Action | User | Manager | D: manager | D: unmanaged | D: managed | D: device | D: visitor | D: off staff | Login |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| session start | ✅ | ✅ | ✅ | ✅ | | | | | |
| session start (autostart) | ✅ | ✅ | ✅ | ✅ | | | | | ✅ |
| session stop | ✅ | ✅ | ✅ | ✅ | | | | | |
| session compact | ✅ | ✅ | ✅ | ✅ | | | | | |
| session type | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | | | |
| session rename | ✅ | ✅ | ✅ | ✅ | ✅ | | | | |
| fix-name | ✅ | ✅ | ✅ | ✅ | ✅ | | | | |
| staff describe | ✅ | ✅ | | ✅ | | | | | |
| staff history add | ✅ | ✅ | | ✅ | | | | | |
| staff hire | ✅ | ✅ | | ✅ | | | | | |
| session spawn | ✅ | ✅ | | ✅ | | | | | |
| staff dismiss | ✅ | ✅ | | ✅ | | | | | |
| staff rotate | ✅ | ⚠️ | | ⚠️ | | | | | |
| session move | ✅ | | ✅ | | | | | | |
| trash add | ✅ | | | | | | | ✅ | |
| session send | ✅ | | | | | | | | |
| staff scope | ✅ | | | | | | | | |
| staff autostart | ✅ | | | | | | | | |
| staff rotate (scoped staffer) | ✅ | | | | | | | | |
| trash restore (own folder) | | | | | | | | | |
| open-items add | ✅ | | | | | | | | |
| open-items update | ✅ | | | | | | | | |
| open-items delete | ✅ | | | | | | | | |
| open-items reassign | ✅ | | | | | | | | |
| staff local-folder assign | ✅ | | | | | | ✅ | | |
| staff local-folder remove | ✅ | | | | | | ✅ | | |

✅ allowed, ⚠️ allowed with the caveat noted below, blank refused.

- `fix-name`, `staff describe`, and `staff history add` also allow the staffer itself.
- The `open-items` actions apply to the manager that owns the item, and allow that manager and you. Managers cannot change each other's items, even when one reports to the other.
- For `staff hire` and `session spawn`, the columns give the relation the caller would have to the new staffer.
- A case of a command with a rule of its own is named as the command with the case after it in brackets, and follows that rule instead of the command's. Rotating a staffer that has a scope follows `staff rotate (scoped staffer)`. Rotating one with tags of its own or a place in autostart, and no scope, follows `staff rotate`; its rotation still rewrites `trust.yaml`, so a session makes it only for a staffer on its own machine.
- `staff rotate` only logs a rotation, for a stopped staffer; its next start carries it out, so who may rotate is settled when the rotation is logged, and whoever starts the staffer needs only the `session start` rule.
- A start by `claudestra autostart` follows `session start (autostart)`, the only rule that allows the login unit, so the login unit starts this machine's autostart staffers and nothing else. Running `autostart` at all follows the rule `autostart` (below): a device scope you allow it starts each autostart staffer that `session start (autostart)` lets it start, and the command reports each other one as refused. Its own session is left out, since it is running.
- `trash restore (own folder)` is the rule `trash restore` applies to a manager, based on the folder the trashed session worked in. By default it allows no one.
- Only you can start, stop, or rename a session that is not on the staff.

**Actions on anything else:**

| Action | Who |
| :--- | :--- |
| trash restore | the user, or a device scope |
| session attach, session fetch, trash purge, trash purge (moved copies), trash purge (rotated sessions), preferences set, uninstall | the user |
| install login-unit, install remote-control | the user |
| tags, machine, permissions, config migrate | the user |
| autostart, --claude | the user, or the login unit |

`--claude` names the claude that runs the sessions a command starts, in place of the one on `PATH`. Which program runs a session decides what that session is, so only you and the login unit may name one, and the config cannot give it to anyone else.

Restricted mode (§2) refuses all actions reserved for you.

### Changing the rules

The tables above are the defaults. To change them, add a `permissions` section to `trust.yaml`. It stores only your changes: for each action, the relations to allow in addition to the default, and the relations to deny. For actions on anything else, list kinds of caller instead of relations.

```yaml
permissions:
  session stop:
    allow: [device-over-managed]
    deny: [manager]
  staff rotate:
    allow: [device-over-managed]
    cases:
      scoped staffer:
        allow: [device-over-manager]
  trash purge:
    cases:
      moved copies:
        allow: [device]
```

A case of a command with a rule of its own goes under the command's `cases`, by the case's name: `scoped staffer` under `staff rotate`, `moved copies` and `rotated sessions` under `trash purge`, and `own folder` under `trash restore`.

The relation names are `user`, `manager`, `device-over-manager`, `device-over-unmanaged`, `device-over-managed`, `device-over-device`, `device-over-visitor`, `device-over-unstaffed`, and `login-over-autostart`. The kind names are `user` and `device`. Use `claudestra permissions allow`, `deny`, and `reset` to edit the section, naming a case with `--case`; only you can run them. `claudestra permissions list` marks every rule your config has changed.

The config has limits, so that no session can extend its own reach or act on the machine with your authority:

- **Taking away:** you can deny any relation or kind except your own.
- **Adding, to an action on a session:** you can allow any relation except the login unit's. `session send` cannot be delegated.
- **Adding, to an action that is otherwise the user's alone, or the user's and the login unit's:** only these, each of them by a device scope, for its own machine and the staffers on it:

| Rule | The config may also allow |
| :--- | :--- |
| staff scope | D: manager, D: unmanaged, D: managed (folder scope only) |
| staff autostart | D: manager, D: unmanaged, D: managed |
| staff rotate (scoped staffer) | D: manager, D: unmanaged, D: managed |
| tags | a device scope (adding only) |
| trash purge (moved copies) | a device scope |
| trash purge (rotated sessions) | a device scope |
| autostart | a device scope |
| trash restore (own folder) | Manager |

- **Fixed:** the config cannot change restricted mode, the rule that sessions cannot act on themselves, who may give `--claude` or start a session as the login unit (which say who a session is, so nothing may grant them), the login unit's place in `autostart`, the `permissions` section itself, giving or taking away device scope, `machine`, `config migrate`, removing a tag, or `session attach`, `session fetch`, `session send`, `install login-unit`, `install remote-control`, `uninstall`, and `preferences set`.

## 5. Files and settings

claudestra reads Claude Code's files (transcripts, session and job files, and settings) on your machine, and only when you or a session run one of its commands. It never sends them to anyone else; the only time they leave the machine is when you move a session to another of your machines with `session send` or `session fetch`. [privacy.md](privacy.md) lists every case where claudestra uses the network.

With more than one machine, the config folder is meant to be synced between them: permissions, open items and migrations rely on every machine seeing the same config, and each file in it is written by one machine only. Every config file records its layout's version; claudestra reads older layouts, writes only the current one, and migrates a file only when you run `config migrate` at your terminal, never to a layout another machine sharing the folder cannot yet read.

claudestra logs every change it makes. It writes:

- a session's files, when it moves or trashes the session, including the working folder recorded in the transcript when it moves one;
- the title of a stopped session when renaming it;
- keystrokes into a session running in its tmux session;
- its config folder, `~/.config/claudestra/`: `trust.yaml`, the staff files, open items, your preferences, and each machine's record of the layouts it reads;
- its state folder, `~/.local/state/claudestra/`: its log, its lock, and backups of files it rewrites;
- your Claude Code settings, `~/.claude/settings.json`, only to install the guard and to turn on Remote Control. It adds entries and leaves the rest of the file alone;
- a shell completion script, plus one marked line in your shell's startup file to load it;
- the login unit, a systemd user unit, if you install it.

claudestra never writes `~/.claude.json`, and never moves or deletes a project's auto-memory. `--copy-memory` copies the memory, adding only files missing at the destination.

claudestra's checks apply only to sessions that go through claudestra, so its config folder also needs protecting from Claude Code's own tools. The guard does this with deny rules and a hook in your Claude Code settings, which refuse tool calls that reach into the config folder. The plugin reinstalls the guard whenever a session starts. The hook matches text, so it catches mistakes but not a session deliberately working around it. Managed settings give stronger protection but need root to install; `claudestra install guard --managed` prints them.

**Remote Control must be on for every session on the machine,** not only for sessions claudestra starts, because sessions coordinate by messaging each other and a session without Remote Control cannot receive messages. It also makes every session reachable through your Claude account, so claudestra leaves turning it on to you, through `claudestra setup` or `claudestra install remote-control`.

**Tags** limit what can be done to particular sessions. You can tag a folder, which covers every session filed in it or below it, or a single session. A session's tags are its own plus those of every folder above it, and a tag cannot be removed from below.

| Tag | Effect |
| :--- | :--- |
| `machine-bound` | The session is never sent or fetched to another machine. |
| `folder-bound` | The session is never moved out of the folder, and never to another machine. |
| `no-trash` | Only you can trash the session, including through `staff rotate`, which trashes a staffer's old session. |
| `no-purge` | The session's trash entry is deleted only when named, never by a bulk purge. |

`machine-bound` and `folder-bound` bind you too, since they exist to catch a mistake; remove the tag first if you mean to move the session. The other tags bind everyone except you. Only you can add or remove tags by default, and you can let a device scope add them on its machine (§4).

## 6. Out of scope

- **Passing work between sessions.** Open items track a manager's own project. They are not a way to hand work to another session, so other sessions cannot add to them. Use SendMessage to send work to a running session. For a stopped manager, keep the work in your own notes until the manager is running again; a device scope can start the manager first.
- **Deciding whether a session is finished.** `claudestra session summary` shows what a session did, but you decide whether its work is done.
- **Sandboxing.** See §2. Use Claude Code's sandbox and permission rules to contain sessions.
