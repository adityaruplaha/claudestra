---
name: plugin
description: Use when changing claudestra's plugin under plugin/ (a tool, a hook, a skill it ships, its manifest), when a change to the command line must reach the plugin's tools, or when changing the messages claudestra and the plugin exchange about compaction. Covers what is generated and what is written by hand, the protocol's version, and the plugin's own checks.
---

# Working on the plugin

The plugin in `plugin/` is TypeScript, run by Claude Code's hooks module. It holds no logic of claudestra's: every tool runs the command line, and what the plugin knows of the command line is written into it from the command line itself.

## What is generated, and what is written by hand

| File | Written by | Holds |
| :--- | :--- | :--- |
| `hooks/commands.ts` | `plugin/generate.py`, from `cli/describe.py` | Every command, with its arguments and options, their flags, types and choices; the global options; and `VERSION`, the claudestra the plugin pins, which is `pyproject.toml`'s |
| `hooks/protocol.ts` | `plugin/generate.py`, from the models in `ops/compact.py` | The types of the three messages of the compaction channel, and `PROTOCOL` |
| `hooks/tools.ts` | hand | For each tool: its name, what the model is told, which of its command's parameters it offers; and `ABSENT`, the commands with no tool, each with why |
| `hooks/compact.ts` | hand | The compaction logic, apart from the hooks module's interface so that tests can stand in for it |
| `hooks/register.ts` | hand | What runs when a session starts, and the wiring of tools and hooks |
| `skills/*/SKILL.md` | hand | The skills the plugin ships to sessions |

Never edit a generated file. After any change to a command, an argument, an option, or a message:

```
uv run python plugin/generate.py
```

`uv run python plugin/generate.py --check` writes nothing and fails if either file is not what it would write; `tests/test_plugin.py` runs it.

## A tool for a command

1. Generate, so that `commands.ts` has the command.
2. In `tools.ts`, add a `Spec`: `name`, `command` (the words that run it), `description`, `kind` (`read` for one that prints JSON, `change` for one that changes something, which is then run with `--yes` and offers `dry_run`, `text` for one with no JSON form), and `inputs`, each naming one of the command's parameters. Say only what the command line cannot: a flag, a type or a list of choices is taken from the command's description, and a tool that names a parameter its command lacks, or leaves one unaccounted for, fails as it is built.
3. A command that waits on a session sets `waits`, so that it gives the command line a timeout inside what the hooks module allows.
4. A command a session may not run, or that needs a terminal, goes in `ABSENT` with the reason, and gets no tool. The command line refuses a session anyway; the tools are a convenience, never the enforcement.
5. `deferred: false` puts a tool in every session's prompt, which every session pays for. The list is short and a test names it; add to it only for a tool nearly every session uses.

## The compaction channel

claudestra and the plugin exchange three files per session, each one message: the plugin's `Marker`, claudestra's `Request`, the plugin's `Answer`. They are pydantic models in `src/claudestra/ops/compact.py`, and every message carries `protocol`.

- To add a field, change a field's meaning, or add a word to `Reply` (`vocabulary.py`): change the model, raise `PROTOCOL` there by one, generate, and bring `hooks/compact.ts` and `hooks/register.ts` to it.
- The plugin takes only requests of its own protocol. claudestra reads the plugin's messages in the protocols it knows: the current one, and the first format, which names no protocol and is what the plugins of 0.5.2 to 0.6.2 write; `_current` in `ops/compact.py` brings an older message to the current protocol as it is read, and is the one place to add a step when the protocol is raised while plugins of the old one are still running. A message of any other protocol counts as none: the session is then compacted by typing `/compact`, and a staffer is stopped without its records turn, which the stop says; restarting the session loads the plugin that matches. So raising the protocol is safe, and a change the other side must know of that does not raise it is the mistake. A new plugin with an older claudestra is not a case to support.
- `docs/architecture.md` §6.8 describes the channel; keep it true.

## The skills the plugin ships

`plugin/skills/` holds what sessions are taught: `cli`, `sessions`, `coordination`, `fan-outs`. They are read by sessions on other people's machines, so they describe claudestra as released, name no person and no machine, and give commands exactly: `tests/test_plugin.py` reads every `` `claudestra …` `` a skill or `plugin/README.md` writes out, and fails on a command or an option that does not exist. They are not the skills in `.agents/skills/`, which are for working on claudestra itself.

## Checks

```
uv run python plugin/generate.py --check
uv run pytest tests/test_plugin.py
claude plugin validate --strict plugin
claude plugin test plugin
```

`validate --strict` type-checks the hooks and their tests against the types of the installed Claude Code, and reads the module as the engine will. `plugin test` runs `plugin/tests/*.test.ts` offline, with the testing kit that comes with Claude Code. CI installs a pinned Claude Code for both (`.github/workflows/ci.yml`); when a check passes locally and fails there, or the reverse, compare versions first.

`plugin/.claude-plugin/plugin.json` carries the plugin's version, which a test holds to `pyproject.toml`'s; it changes only at a release (see `releasing`).
