---
name: testing
description: Use when writing or changing a test in claudestra, when a test seems to need a patch of a module, a parameter or switch in the source that only a test would use, or a wait, and when a command's output changes. Covers the fixture home that every test builds its world on, scripted answers, the stand-ins for tmux, claude and the other machine, and the golden files.
---

# Writing tests

A test builds a world, runs the code a person or a session would run, and looks at what happened: the files, what was returned, what was printed. It does not reach into a module to replace a part of it, and nothing in `src/` exists so that a test can. `tests/conftest.py` has everything below.

## The world: `Home`

Every test gets `home`, a `Home` on a temporary folder: a home folder with `.claude/projects`, a config folder, claudestra's own state, cache and unit paths, a tmux server on a socket of its own, a clock, a lock, and whoever is calling. Nothing in it is the user's.

Lay out what the test needs:

- `home.folder("w")` makes `~/w`. `home.transcript(A, folder)` files a session there; `aged(...)` around it makes it look untouched for an hour, past the guard against sessions just written.
- `home.staff_file(A, "one", {HERE: "~/w"})` puts a session on the staff. `home.trust(text)` writes `trust.yaml` as given; `home.this_machine(scopes)` writes one describing this machine.
- `A`, `B`, `C`, `D` are session IDs; `HERE` is this machine's name.

Then say who calls and get the context:

- `home.acting(HUMAN)` for the user at a terminal, `home.acting(LOGIN)` for the login unit, `home.acting(Caller(Kind.DEVICE, A, "dev"))` for a device scope.
- `home.manager(B, "mgr", folder)` lays out a manager and returns its `Caller` for `home.acting`.
- `acting` asserts that claudestra, reading the process chain and the config the test wrote, finds the caller the test named. A test never tells the code who is calling; it lays out a world in which that caller is who is calling.

`home.context()` builds a fresh context from the world as it is now, as one process would.

## Running the code

- **An action:** construct it and call `perform()`. A refusal is `pytest.raises(Refused, match="...")`, matched on the words a person would read.
- **A command:** `run(app, ["staff", "describe", "one", "new work"])` runs it as one process would, with a context of its own; check `exit_code` and `output`. Add `"--json"` and parse the output where the record is what matters.
- **Questions:** the `at_terminal` fixture puts a person there. `home.prompter.answer(...)` gives the answers in order; an answer may be a function of what was asked, to pick from what was offered. `home.prompter.every("confirm", True)` answers every question of a kind. A question with no answer fails the test, and so does an answer nothing asked for. Without `at_terminal`, nobody is there, which is how a session runs claudestra.

## Stand-ins are adapters, handed in

The context is built from what `Home` holds, so a stand-in is set there and the code under test is not touched:

- **claude:** the `server` fixture gives a script that records its arguments and waits, and sets `home.claude` to it. `argv(tmp)` reads what it was started with.
- **tmux** is real, on the test's own socket (`home.tmux`); `home.keys(window, ...)` presses keys in a window.
- **The other machine:** `far_side(tmp_path)` gives a second home on this disk and a transport to it; set `home.transport`.
- **Time:** `home.clock` is `Brisk`, on which waits pass ten times as fast. A new wait in the source goes through `Clock.wait_until`, and is then short in every test with nothing more to do.
- **The process chain:** `home.fake_proc([...])` writes a `/proc` of the test's making; set `home.proc` and `home.parent`.
- **The lock:** `home.lock` waits a fifth of a second, so a test of a lock held elsewhere is refused soon.

If the code under test needs something else from outside (a program, the network, the time, a path), make it a collaborator the context holds and give `Home` a stand-in for it. That is a change to the design, not a workaround: read the `design` skill.

## Patches

`tests/test_design.py` lists every `monkeypatch.setattr` in the tests, with the reason for each, and fails on one that is not listed. The reasons that hold are few: a constant that sets how long to wait for a stand-in that never answers; a program or a service of the machine running the tests (systemd, the installed `claude`, the network); and a fault made to happen at one point, to see what is put back. A patch that selects a branch, replaces a function with one that returns what the test wants, or stops something the source should not have been doing is a seam; change the source so the test has no need of it.

## What makes a test worth keeping

- It states a property of a class of input, in its name, as a sentence: `test_a_change_that_fails_is_logged_as_failed`. Parametrize over the class where there are several members.
- It would fail if the behaviour broke, and passes for no other reason. A test of how the code is arranged, as opposed to what it does, belongs in `tests/test_design.py` and only there.
- It reads top to bottom: the world, the act, what is checked.
- A test that needs a bypass later was the wrong test. Do not weaken a test to make a change pass; if the behaviour is meant to change, change the test and say so in the commit.

## Output that sessions and scripts read

`tests/test_golden.py` runs short scenarios of the changing commands and holds what each prints, as text and as `--json`, to the files in `tests/golden/`, with what varies between runs replaced by a name. When a change of output is meant:

```
uv run pytest tests/test_golden.py --write-golden
git diff tests/golden
```

The diff is the review: every line in it is a change someone who reads that output will see.

## Running

`uv run pytest` runs everything, in under a minute. `uv run pytest tests/test_steps.py -q` runs one file, `-k words` one test.
