---
name: releasing
description: Use when releasing a new version of claudestra, bumping its version, tagging, or checking why the release workflow refused a tag. The steps in order, which files carry the version and which of them are written by a command, and what the workflow does once the tag is pushed.
---

# Releasing

A release is one commit that changes the version, and a tag on it. There is no changelog: the commit history is the record, and the GitHub release's notes are generated from it. A release is the owner's decision; do not bump the version, tag or push one unasked.

## Before

- Everything meant for the release is committed, and every check in `AGENTS.md` passes on that commit.
- If a config file's layout gained a version since the last release, the release's commit message says so: `config migrate` will not write the new layout to a shared config folder until every machine in `trust.yaml` runs a release that reads it (see `config-files`).
- If the compaction channel's `PROTOCOL` went up, say that running sessions take the new plugin when they are restarted (see `plugin`).

## The version

`pyproject.toml` is the source. Four other places carry it:

| Where | How it gets there |
| :--- | :--- |
| `uv.lock` | `uv lock` |
| `plugin/hooks/commands.ts` (`VERSION`, what the plugin pins) | `uv run python plugin/generate.py` |
| `plugin/.claude-plugin/plugin.json` | by hand |
| `README.md`, the install command's `@v<version>` | by hand |

`tests/test_plugin.py` fails while the plugin's manifest, the README's install command or the generated file names another version, so a place missed is caught by `uv run pytest`.

## Steps

1. Set `version` in `pyproject.toml`, as `MAJOR.MINOR.PATCH`. Which part goes up is the owner's to say.
2. `uv lock`
3. `uv run python plugin/generate.py`
4. Set the version in `plugin/.claude-plugin/plugin.json` and in `README.md`'s install command.
5. Run every check in `AGENTS.md`.
6. Commit those five files alone, with the message `Release <version>: <what the release brings, as one sentence of its main changes>.` Earlier ones are the model: `git log --grep='^Release' --format=%s`.
7. Tag the commit `v<version>` and push the branch and the tag.

## What the workflow does

`.github/workflows/release.yml` runs on a tag `v*`:

1. It checks that the tag, less its `v`, is the version in `pyproject.toml`, and fails naming both if not.
2. It runs CI (`.github/workflows/ci.yml`): the tests, ruff, the layers, the types, the plugin's generated files, the plugin's own checks, and a build of the package installed into a clean environment and run.
3. It creates the GitHub release for the tag, with notes generated from what was merged since the last one.

If the first check fails, the tag is on the wrong commit or the version was not set: delete the tag, fix, and tag again. Nothing is published before all three pass.

## After

The plugin pins the version it was released with, so a session gets the new claudestra when its plugin updates; with the plugin's `auto_install` off, which is the default, the user is shown the command that installs it. A checkout is installed for use with `uv tool install --editable .`.
