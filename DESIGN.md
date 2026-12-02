# claudestra: design

This document explains what claudestra does, the rules it enforces, and what it deliberately does not do, so you can decide whether it fits the way you work with Claude Code. See the [README](README.md) to get started, [USAGE.md](USAGE.md) for the full command reference, and [ARCHITECTURE.md](ARCHITECTURE.md) for implementation details.

## 1. Overview

claudestra runs long-lived Claude Code sessions as a staff, on one or more machines, with some sessions managing others within limits you set. It tracks every session on each machine, starts and stops sessions in its own tmux session with Remote Control on, moves sessions between folders and machines, finds forks and stale state, and moves sessions to a trash instead of deleting them.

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
- Only `purge` deletes anything, and by default only you can run it. Removing a session moves it to claudestra's trash, and you can restore it exactly as it was.
- Each session's conversation lives under one folder on one machine. A second copy is a fork, and no claudestra operation creates one.
- claudestra has no database. It reads Claude Code's files on every command and reads them again just before making a change.
- Claude Code's file format is internal and can change with any release. claudestra checks every fact it relies on, on the machine where it runs (`claudestra doctor`), and refuses to run a command whose checks fail.

## 3. The chain of command

- You can do anything. By default, only you can grant or revoke scopes, purge the trash, move sessions between machines, attach to claudestra's tmux session, install the login unit, or turn Remote Control on. You can delegate some of these to a device scope (§4).
- A manager runs its specialists. It can start, stop, compact, rename, and type into them, hire and dismiss specialists in its folder, and start new sessions there. A manager's folder counts only if its own session is filed and running there, so editing a staff file cannot extend its reach.
- A device scope runs the machine. It can start, stop, compact, and move managers, and run any specialist that no manager covers. It can start a new session in any folder no manager covers; for a folder a manager covers, it asks that manager to start the session.
- The login unit can only start the machine's autostart staffers at login.
- A specialist cannot run other sessions. It reports to its manager.

When a session starts a new session, claudestra adds the new one to the staff along with its brief, so the starting session can manage it. Only you can start a session that is not on the staff. New sessions always start in your default permission mode, not in the mode of the session that started them, so a session running with permissions bypassed cannot pass that on.

## 4. Permissions

Each action has a single rule. Run `claudestra permissions` to see the current rules. A test checks the tables below against the code.

Relations, where D stands for a device scope:

| Column | Caller | Session |
| :--- | :--- | :--- |
| User | you, with no Claude process in the chain | any |
| Manager | a manager | a specialist it manages |
| D: manager | a device scope | a manager |
| D: unmanaged | a device scope | a specialist no manager covers |
| D: managed | a device scope | a specialist under a manager |
| D: device | a device scope | another device scope |
| D: off staff | a device scope | a session not on the staff |
| Login | the login unit | an autostart staffer on this machine |

**Actions on a session:**

| Action | User | Manager | D: manager | D: unmanaged | D: managed | D: device | D: off staff | Login |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| start | ✅ | ✅ | ✅ | ✅ | | | | ✅ |
| stop | ✅ | ✅ | ✅ | ✅ | | | | |
| compact | ✅ | ✅ | ✅ | ✅ | | | | |
| type | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | | |
| rename | ✅ | ✅ | ✅ | ✅ | ✅ | | | |
| fix-name | ✅ | ✅ | ✅ | ✅ | ✅ | | | |
| describe | ✅ | ✅ | | ✅ | | | | |
| staff history add | ✅ | ✅ | | ✅ | | | | |
| hire | ✅ | ✅ | | ✅ | | | | |
| spawn | ✅ | ✅ | | ✅ | | | | |
| dismiss | ✅ | ✅ | | ✅ | | | | |
| rotate | ✅ | ⚠️ | | ⚠️ | | | | |
| move | ✅ | | ✅ | | | | | |
| trash | ✅ | | | | | | ✅ | |
| send | ✅ | | | | | | | |
| trust grant | ✅ | | | | | | | |
| trust revoke | ✅ | | | | | | | |
| trust autostart | ✅ | | | | | | | |
| rotate a staffer in trust.yaml | ✅ | | | | | | | |
| restore a specialist | | | | | | | | |
| open-items add | ✅ | | | | | | | |
| open-items update | ✅ | | | | | | | |
| open-items delete | ✅ | | | | | | | |
| open-items reassign | ✅ | | | | | | | |
| local-folder assign | ✅ | | ✅ | ✅ | ✅ | ✅ | | |
| local-folder remove | ✅ | | ✅ | ✅ | ✅ | ✅ | | |

✅ allowed, ⚠️ allowed with the caveat noted below, blank refused.

- `fix-name`, `describe`, and `staff history add` also allow the staffer itself.
- The `open-items` actions apply to the manager that owns the item, and allow that manager and you. Managers cannot change each other's items, even when one reports to the other.
- For `hire` and `spawn`, the columns give the relation the caller would have to the new staffer.
- Rotating a staffer that has a scope or starts at login changes `trust.yaml`, so it follows the `rotate a staffer in trust.yaml` rule instead of the `rotate` rule.
- `restore a specialist` is the rule `restore` applies to a manager, based on the folder the trashed session worked in. By default it allows no one.
- Only you can start, stop, or rename a session that is not on the staff.

**Actions on anything else:**

| Action | Who |
| :--- | :--- |
| restore | the user, or a device scope |
| attach, fetch, install, preferences, purge, purge moved copies, remote-control, uninstall | the user |
| trust protect, trust machine, trust permissions | the user |

Restricted mode (§2) refuses all actions reserved for you.

### Changing the rules

The tables above are the defaults. To change them, add a `permissions` section to `trust.yaml`. It stores only your changes: for each action, the relations to allow in addition to the default, and the relations to deny. For actions on anything else, list kinds of caller instead of relations.

```yaml
permissions:
  stop:
    allow: [device-over-managed]
    deny: [manager]
  trust grant:
    allow: [device-over-unmanaged, device-over-managed]
```

The relation names are `user`, `manager`, `device-over-manager`, `device-over-unmanaged`, `device-over-managed`, `device-over-device`, `device-over-unstaffed`, and `login-over-autostart`. The kind names are `user` and `device`. Use `claudestra trust permissions allow`, `deny`, and `reset` to edit the section; only you can run them. `claudestra permissions` marks every rule your config has changed.

The config has limits, so that no session can extend its own reach or act on the machine with your authority:

- **Taking away:** you can deny any relation or kind except your own.
- **Adding, to an action on a session:** you can allow any relation except the login unit's. `send` cannot be delegated.
- **Adding, to an action that is otherwise the user's alone:** only these, each of them by a device scope, for its own machine and the staffers on it:

| Rule | The config may also allow |
| :--- | :--- |
| trust grant | D: unmanaged, D: managed (folder scope only) |
| trust revoke | D: manager |
| trust autostart | D: manager, D: unmanaged, D: managed |
| rotate a staffer in trust.yaml | D: manager, D: unmanaged, D: managed |
| trust protect | a device scope (protecting only) |
| purge moved copies | a device scope |
| restore a specialist | Manager |

- **Fixed:** the config cannot change restricted mode, the rule that sessions cannot act on themselves, the `permissions` section itself, granting device scope, `trust machine`, unprotecting a folder, or `attach`, `fetch`, `send`, `install`, `remote-control`, `uninstall`, and `preferences`.

## 5. Files and settings

claudestra reads Claude Code's files (transcripts, session and job files, and settings) on your machine, and only when you or a session run one of its commands. It never sends them to anyone else; the only time they leave the machine is when you move a session to another of your machines with `machine send` or `machine fetch`. [PRIVACY.md](PRIVACY.md) lists every case where claudestra uses the network.

claudestra logs every change it makes. It writes:

- a session's files, when it moves or trashes the session, including the working folder recorded in the transcript when it moves one;
- the title of a stopped session when renaming it;
- keystrokes into a session running in its tmux session;
- its config folder, `~/.config/claudestra/`: `trust.yaml`, the staff files, open items, and your preferences;
- its state folder, `~/.local/state/claudestra/`: its log, its lock, and backups of files it rewrites;
- your Claude Code settings, `~/.claude/settings.json`, only to install the guard and to turn on Remote Control. It adds entries and leaves the rest of the file alone;
- a shell completion script, plus one marked line in your shell's startup file to load it;
- the login unit, a systemd user unit, if you install it.

claudestra never writes `~/.claude.json`, and never moves or deletes a project's auto-memory. `--copy-memory` copies the memory, adding only files missing at the destination.

claudestra's checks apply only to sessions that go through claudestra, so its config folder also needs protecting from Claude Code's own tools. The guard does this with deny rules and a hook in your Claude Code settings, which refuse tool calls that reach into the config folder. The plugin reinstalls the guard whenever a session starts. The hook matches text, so it catches mistakes but not a session deliberately working around it. Managed settings give stronger protection but need root to install; `claudestra install guard --managed` prints them.

**Remote Control must be on for every session on the machine,** not only for sessions claudestra starts, because sessions coordinate by messaging each other and a session without Remote Control cannot receive messages. It also makes every session reachable through your Claude account, so claudestra leaves turning it on to you, through `claudestra setup` or `claudestra install remote-control`.

You can mark folders as protected, for work that must stay on one machine. claudestra never moves, sends, or fetches a session out of a protected folder. Everything else works as usual inside one.

## 6. Out of scope

- **Passing work between sessions.** Open items track a manager's own project. They are not a way to hand work to another session, so other sessions cannot add to them. Use SendMessage to send work to a running session. For a stopped manager, keep the work in your own notes until the manager is running again; a device scope can start the manager first.
- **Deciding whether a session is finished.** `claudestra summary` shows what a session did, but you decide whether its work is done.
- **Sandboxing.** See §2. Use Claude Code's sandbox and permission rules to contain sessions.
