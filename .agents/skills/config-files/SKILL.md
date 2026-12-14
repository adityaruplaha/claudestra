---
name: config-files
description: Use when adding or changing a field in trust.yaml, a staff file, preferences.yaml, an open-items file or a trash manifest, when adding a new kind of file claudestra keeps, or when a layout needs a new version and a migration step. Covers the model, the one way to read and write, undoing a change, and how machines on different releases stay compatible.
---

# Changing the files claudestra keeps

Every kind of file is declared once in `src/claudestra/config.py` as a `ConfigFile` (`config_file.py`): `TRUST`, `STAFF`, `PREFERENCES`, `OPEN_ITEMS`, `MANIFEST`. Everything that reads or writes a file of a kind goes through it and holds the kind's pydantic model from `schema.py`, never the parsed YAML. `docs/architecture.md` §6.1 describes the mechanism.

## Decide first: does the layout change?

The config folder is shared between the user's machines, which may run different releases. A release that does not know a key must not lose it or misread it.

- **A new optional key that an older release may ignore** needs no new version, provided the older release keeps it when it writes the file. Check how the kind treats a key it does not know: the model in `schema.py` either forbids it, which makes it an error there, or keeps it. If the older release would report it as an error or drop it on writing, it is a layout change.
- **A renamed, moved or retyped key, or a changed meaning,** is a layout change: a new version and a step.

## A field, with no layout change

1. Add it to the kind's model in `schema.py`, typed as narrowly as it can be: an enumeration from `vocabulary.py` for a closed set, a constrained type for text. Give it a default, so that a file without it reads.
2. If a failure in it should be worded for the person, add its wording to the kind's wording table there.
3. If the rest of the code asks for it through `Trust` (`trust.py`), carry it across in `config.load`.
4. Write the edit as a function from the model to the new model, beside the others for that file: `ops/trust_file.py` for `trust.yaml`, `ops/staff.py` for a staff file, `ops/preferences.py`, `ops/open_items.py`. The caller applies it with `KIND.change(path, edit)`.
5. `trust.yaml` is written by `config.trust_text`, which lays the file out by hand, with its generated comments: add the key there, or it is not written. `ConfigFile` reads back what it is about to write and refuses if it does not read as intended, so a key left out is caught on the first write.
6. The change is made by an action (see `adding-a-command`). `change` returns the file's text before; an action that changes the file as one part of several pushes `KIND.restore(path, before)` onto its `Undo`.
7. Update the sample of the file in `docs/architecture.md` §6.

## A new layout version

`tests/test_config_file.py::test_a_new_version_of_trust_yaml_is_its_step_and_its_number` walks through this; read it first.

1. In `layouts.py`, write the step: a function taking the file as plain data at version N, changing it in place to N+1, and returning a line for each thing it changed. It must cope with a file that is malformed in the way people write files; a `KeyError`, `TypeError`, `ValueError` or `AttributeError` from it is reported as a file that cannot be read at that version.
2. Add the step to the kind's `Layout` under N, and raise its version to N+1. That is the whole registration: reading applies the steps in memory, `write` and `change` refuse a file in an older layout, and `config migrate` writes it out.
3. Change the model in `schema.py` to the new layout only. Nothing but the step knows the old one.
4. Test the step on an old file as a person would have written it, and that the file is not changed until `config migrate` runs.
5. Describe the old version in `docs/architecture.md` §6.1, where the versions are listed.

`config migrate` refuses a step while another machine in `trust.yaml` cannot read the new layout, going by that machine's record in `machines.d/`, so a new version reaches a shared folder only once every machine runs a release that reads it. Say so in the release's description.

## A new kind of file

1. Its model in `schema.py`, its `Layout` at version 1 in `layouts.py` (in `LAYOUTS` if it lives in the shared config folder), and its `ConfigFile` in `config.py`.
2. Choose its flags deliberately: `whole` if one failure should cost the whole file, where otherwise it costs its entry; `mends` only if dropping what does not read is harmless; `keeps_comments` only if people write the file by hand.
3. If it lives in the config folder, list it in `config.files`, which is what `config check` reads and `config migrate` brings up to date.
4. Who writes it: a file in the shared folder is written by one machine only, as an open-items file is written by the machine its manager lives on, so that two machines never write one file.

## What not to do

- Do not parse one of these files with `yaml.safe_load` or `json.loads` outside `ConfigFile`.
- Do not hand the parsed `dict` to other code; hand the model.
- Do not write a file with `write_text`; `ConfigFile` validates, reads back and replaces atomically.
- Do not read the user's real config folder while working. Tests build their own (see `testing`).
