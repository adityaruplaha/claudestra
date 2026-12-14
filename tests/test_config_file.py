"""The one mechanism every kind of config file is read, written, versioned and changed through (config_file.py,
config.py): the layout gate, what is written reading back, a change and its undo, and what a new layout version
of a kind takes."""

from __future__ import annotations

import dataclasses

import pytest
import yaml

from claudestra import config
from claudestra.actions.staff_scope import StaffScope
from claudestra.cli import app
from claudestra.config_file import ConfigFile
from claudestra.errors import Refused
from claudestra.layouts import Layout
from claudestra.ops import staff as staff_ops
from claudestra.ops import trust_file
from claudestra.portable import machine_id
from claudestra.schema import OpenItem, OpenItems, StaffEntry
from claudestra.vocabulary import Scope

from conftest import HERE, HUMAN, A, B, Home, run

CHOSEN = config.PREFERENCES.model.model_validate({"when-away": "wait"})
STAFFER = StaffEntry(name="one", folders={HERE: "~/w"}, description="Works on w.")
ITEMS = OpenItems(items=[OpenItem(id="01HF7YAT00AAAAAAAAAAAAAAAA", title="write the notes")])

# Each kind kept in the config folder, where a file of it is kept, and something it may hold.
KINDS = [
    pytest.param(
        config.TRUST, config.TRUST_FILE, trust_file.set_scope(A, Scope.DEVICE)(config.TRUST.model()), id="trust"
    ),
    pytest.param(config.PREFERENCES, config.PREFERENCES_FILE, CHOSEN, id="preferences"),
    pytest.param(config.STAFF, f"{config.STAFF_DIR}/{A}.yaml", STAFFER, id="staff"),
    pytest.param(config.OPEN_ITEMS, f"{config.OPEN_ITEMS_DIR}/{A}.yaml", ITEMS, id="open-items"),
]


@pytest.mark.parametrize(("kind", "where", "value"), KINDS)
def test_a_kind_reads_what_it_wrote_and_a_change_is_undone_by_its_text_before(
    home: Home, kind: ConfigFile, where: str, value
):
    path = home.config / where
    assert kind.write(path, value) is None  # there was no file
    first = path.read_text()
    read = kind.read(path)
    assert read.value == value and not read.errors and read.version == kind.layout.version
    assert first.startswith(kind.header) and ("version:" in first) == (kind.layout.version > 1)
    before = kind.change(path, lambda held: held)
    assert before == first == path.read_text()  # a change that changes nothing writes the same bytes
    kind.restore(path, None)
    assert not path.exists()
    kind.restore(path, first)
    assert path.read_text() == first


@pytest.mark.parametrize(("kind", "where", "value"), KINDS)
def test_a_file_in_another_layout_is_not_written_over(home: Home, kind: ConfigFile, where: str, value):
    path = home.config / where
    kind.write(path, value)
    body = yaml.safe_load(path.read_text())
    newer = yaml.safe_dump({**body, "version": kind.layout.version + 1})
    path.write_text(newer)
    assert kind.read(path).value is None and "update claudestra" in kind.read(path).errors[0]
    for write in (lambda: kind.write(path, value), lambda: kind.change(path, lambda held: held)):
        with pytest.raises(Refused, match="newer than this claudestra; update claudestra"):
            write()
    assert path.read_text() == newer


def test_a_change_that_would_not_read_back_is_refused_and_nothing_is_written(home: Home):
    f = home.config / config.STAFF_DIR / f"{A}.yaml"
    config.STAFF.write(f, STAFFER)
    before = f.read_text()
    with pytest.raises(Refused, match="does not read back as intended.*description must say what"):
        staff_ops.set_description(f, "  ")
    assert f.read_text() == before


def test_a_file_holding_what_does_not_read_is_fixed_by_hand_before_it_changes_unless_its_kind_mends(home: Home):
    home.trust(f"sessions:\n  {A}:\n    scope: folder\n  {B}:\n    scope: manager\n")
    t = home.config / config.TRUST_FILE
    before = t.read_text()
    assert config.TRUST.read(t).value.sessions.keys() == {A}  # the entry that does not read costs only itself
    with pytest.raises(Refused, match=f"{B}.*fix trust.yaml by hand"):
        config.TRUST.change(t, trust_file.set_scope(A, None))
    assert t.read_text() == before
    p = home.config / config.PREFERENCES_FILE
    p.write_text(f"version: {config.PREFERENCES.layout.version}\nwhen-away: wait\nfan-out-model: nonsense\n")
    config.PREFERENCES.change(p, lambda held: held)
    assert yaml.safe_load(p.read_text()) == {"version": config.PREFERENCES.layout.version, "when-away": "wait"}


def test_a_new_version_of_trust_yaml_is_its_step_and_its_number(home: Home, monkeypatch: pytest.MonkeyPatch):
    """The walk-through of a layout change: the kind's layout gains a version and the step to it, and with that
    alone an older file reads as the new layout, is reported, is not changed until it is migrated, and is
    migrated by `config migrate`."""
    was = config.TRUST.layout

    def no_trailing_slash(raw: dict) -> list[str]:
        out = []
        for host, machine in (raw.get("machines") or {}).items():
            for entry in machine.get("protected") or []:
                if entry["folder"].endswith("/"):
                    entry["folder"] = entry["folder"].rstrip("/")
                    out.append(f"{entry['folder']} on {host}: written without its trailing slash")
        return out

    layout = Layout(was.name, was.key, was.version + 1, {**was.steps, was.version: no_trailing_slash})
    monkeypatch.setattr(config, "TRUST", dataclasses.replace(config.TRUST, layout=layout))

    home.transcript(A, home.folder("w"))
    home.staff_file(A, "mgr", {HERE: "~/w"})
    home.trust(
        f"version: {was.version}\nmachines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {machine_id()}\n"
        "    protected:\n      - folder: ~/lab/\n        tags: [no-trash]\n"
    )
    file = home.config / config.TRUST_FILE
    old = file.read_text()
    c = home.acting(HUMAN)
    assert [f for f, _ in c.trust.protected_raw[HERE]] == ["~/lab"]  # read through the step, in memory
    checked = run(app, ["config", "check"]).output
    assert f"trust.yaml is version {was.version}" in checked and "config migrate" in checked
    with pytest.raises(Refused, match=f"brings it to version {layout.version} with `claudestra config migrate`"):
        StaffScope(A, Scope.FOLDER).perform()
    assert file.read_text() == old
    migrated = run(app, ["config", "migrate", "-y"])
    assert migrated.exit_code == 0, migrated.output
    assert f"trust.yaml: version {was.version} becomes version {layout.version}" in migrated.output
    assert "written without its trailing slash" in migrated.output
    raw = yaml.safe_load(file.read_text())
    assert raw["version"] == layout.version and raw["machines"][HERE]["protected"][0]["folder"] == "~/lab"
    home.acting(HUMAN)
    StaffScope(A, Scope.FOLDER).perform()
    assert yaml.safe_load(file.read_text())["sessions"] == {A: {"scope": "folder"}}
    assert "config migrate" not in run(app, ["config", "check"]).output
    file.write_text(file.read_text().replace(f"version: {layout.version}", f"version: {layout.version + 1}"))
    assert f"reads up to version {layout.version}" in run(app, ["config", "check"]).output


def test_every_file_of_the_config_folder_is_listed_with_its_kind(home: Home):
    for kind, where, value in (p.values for p in KINDS):
        kind.write(home.config / where, value)
    (home.config / config.STAFF_DIR / "notes.yaml").write_text("not a staffer\n")
    found = [(kind, str(path.relative_to(home.config))) for kind, path in config.files(home.config)]
    assert found == [(kind, where) for kind, where, _ in (p.values for p in KINDS)]
