# claudestra: orchestrating Claude Code sessions

claudestra runs Claude Code sessions as a long-lived staff, on one or more machines, with some sessions managing others within limits you set. It tracks every session, starts and stops sessions in its own tmux session with Remote Control on, moves sessions between folders and machines, finds forks and stale state, and moves sessions to a trash instead of deleting them.

The command is `claudestra`, also installed as `clost`.

- [Usage](docs/usage.md) covers every command.
- [Design](docs/design.md) explains the rules claudestra enforces and what it deliberately does not do, so you can decide whether it suits you.
- [Architecture](docs/architecture.md) describes how it is built.

## Requirements

- Linux, with tmux and [uv](https://docs.astral.sh/uv/).
- Claude Code, with Remote Control on for every session, since sessions coordinate by messaging each other. `clost setup` turns it on.
- systemd, if you want staffers to start at login.

## Installing

claudestra ships as a Claude Code plugin, and this repository is its own marketplace:

```
/plugin install claudestra --marketplace adityaruplaha/claudestra
```

On Claude Code older than 2.1.275, add the marketplace first with `/plugin marketplace add adityaruplaha/claudestra`, then run `/plugin install claudestra@claudestra`.

When a session starts, the plugin checks that the claudestra version it pins is installed. If it is not, the plugin shows the install command, and a session can offer to run it for you; turn on the plugin's `auto_install` option in `/config` to have the plugin run it itself. To install the CLI yourself, with or without the plugin:

```
uv tool install git+https://github.com/adityaruplaha/claudestra@v0.6.2
```

Then run this in a terminal:

```
clost setup
```

`setup` goes through each step not yet done, showing what it will do and asking first: adding this machine to `trust.yaml`, installing the guard that keeps sessions out of claudestra's config, turning on Remote Control, choosing a device-scope manager that starts at login, installing the login unit and shell completion, and setting your preferences. You can run it again at any time, and it skips what is done.

## The staff

- A **session** is any Claude Code session.
- A **staffer** is a session on the staff. Its staff file records its name, its working folder on each machine, and a description of its work.
- A **manager** is a staffer with folder scope. It runs the staffers whose folders are inside its own.
- A **device scope** is the machine's top manager, reporting to you. It runs the managers, and any staffer no manager covers.
- A **specialist** is a staffer with no scope.

You give staffers their scope with `clost staff scope`, and managers and device scopes hire and run specialists within them. claudestra identifies the caller from the process chain, so a session cannot pretend to be someone else, and when a Claude process is in the chain, claudestra refuses anything reserved for you. Run `clost whoami` to see who claudestra takes you to be, and `clost permissions` to see who may do what.

## First steps

```
clost session list               # every session on this machine
clost staff list --tree          # the staff, and who manages whom
clost staff hire SESSION --description "what it works on"
clost session start NAME         # run a staffer in claudestra's tmux
clost session peek NAME          # see the end of its screen
clost session summary SESSION    # is a session finished?
clost trash add SESSION          # remove a session, recoverably
```

See [Usage](docs/usage.md) for the rest.

## Developing

```
uv sync
uv run pytest
uv run ruff check
uv run ruff format
uv run lint-imports
uv run pyright
uv run python plugin/generate.py --check
claude plugin validate --strict plugin
claude plugin test plugin
```

Install a checkout with `uv tool install --editable .`. Tests never touch real sessions. [AGENTS.md](AGENTS.md) gives the rules the code keeps to and [Architecture](docs/architecture.md) how it is built; `.agents/skills/` holds a recipe for each kind of change, a release among them.

## Privacy and security

claudestra collects nothing and sends nothing anywhere. The [privacy note](docs/privacy.md) lists the few cases where it uses the network and how to turn each off. Report a vulnerability privately, as [SECURITY.md](SECURITY.md) describes.

## Licence

Apache License 2.0; see [LICENSE](LICENSE). Redistributions must include the [NOTICE](NOTICE) file.
