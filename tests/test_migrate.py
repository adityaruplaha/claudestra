"""Config layouts and their migrations (layouts.py, ops/migrate.py): each kind's steps, reading an older file through them, a
newer one refused, `config migrate` across kinds and its undo, each machine's record, and the gate it gives."""

from __future__ import annotations

import pytest
import yaml

from claudestra import checks, layouts
from claudestra.actions.config_migrate import ConfigMigrate, needed
from claudestra.cli import app, base
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.ops import migrate
from claudestra.ops import open_items as items_ops
from claudestra.ops import preferences as prefs
from claudestra.ops.inspect import config_report
from claudestra.portable import machine_id
from claudestra.preferences import PREFERENCES
from claudestra.vocabulary import Case, RuleName

from conftest import HERE, HUMAN, A, Home, doctor, run

OTHER = "othermachine"


def _trust(home: Home, version: int | None = None, other: bool = True) -> None:
    """trust.yaml naming this machine, and with `other` a second one, at `version` (the current one by default)."""
    machines = f"machines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {machine_id()}\n"
    if other:
        machines += f"  {OTHER}:\n    home: /home/u\n    machine_id: abc\n"
    (home.config / "trust.yaml").write_text(f"version: {version or layouts.TRUST.version}\n{machines}")


@pytest.mark.parametrize("layout", layouts.LAYOUTS, ids=lambda layout: layout.key)
def test_every_layout_has_a_step_from_each_older_version_and_refuses_a_newer_one(layout: layouts.Layout):
    assert sorted(layout.steps) == list(range(1, layout.version))
    raw, _ = layout.upgrade({"version": 1})
    assert raw["version"] == layout.version
    with pytest.raises(Refused, match="update claudestra"):
        layout.upgrade({"version": layout.version + 1})
    with pytest.raises(Refused, match="whole number"):
        layout.upgrade({"version": "two"})


def test_upgrade_works_on_a_copy_and_a_step_that_cannot_read_the_file_says_so():
    raw = {"version": 1, "machines": {"h": {"protected": ["~/x"]}}}
    up, changed = layouts.TRUST.upgrade(raw)
    assert raw["machines"]["h"]["protected"] == ["~/x"]
    assert up["machines"]["h"]["protected"] == [{"folder": "~/x", "tags": list(layouts.V1_PROTECTED)}]
    assert changed and up["version"] == layouts.TRUST.version
    with pytest.raises(Refused, match="cannot be read as version 1"):
        layouts.TRUST.upgrade({"version": 1, "permissions": {"start": {"allow": 3}}})


def _warnings() -> list[str]:
    c = Context.current()
    return config_report(c.fs, c.trust, HERE)[1]


def test_an_older_preferences_file_is_read_through_its_steps_and_changes_only_after_its_migration(home: Home):
    _trust(home, other=False)
    home.acting(HUMAN)
    _trust(home, other=False)
    retired = next(iter(layouts.RETIRED))
    p = prefs.path(home.config)
    p.write_text(f"version: 1\n{retired}: always\nwhen-away: wait\n")
    assert prefs.load(home.config)["when-away"] == "wait" and retired not in prefs.load(home.config)
    assert not prefs.problems(home.config)  # nothing in it fails to read; it is only old
    with pytest.raises(Refused, match="config migrate"):
        prefs.save(home.config, "when-away", "continue")
    Context.current().refresh()
    assert needed(home.config)
    assert any("preferences.yaml is version 1" in w and "config migrate" in w for w in _warnings())
    m = ConfigMigrate()
    m.check()
    assert m.plan().lines[0] == f"preferences.yaml: version 1 becomes version {layouts.PREFERENCES.version}"
    assert any(retired in line for line in m.plan().lines)
    m.perform()
    raw = yaml.safe_load(p.read_text())
    assert raw == {"version": layouts.PREFERENCES.version, "when-away": "wait"} and not prefs.problems(home.config)
    prefs.save(home.config, "when-away", "continue")
    assert prefs.load(home.config)["when-away"] == "continue"


def test_a_renamed_preference_keeps_its_value_under_its_new_name(home: Home):
    _trust(home, other=False)
    p = prefs.path(home.config)
    for old, new in layouts.RENAMED.items():
        value = next(iter(PREFERENCES[new].choices))
        p.write_text(f"version: 2\n{old}: {value}\n")
        assert prefs.load(home.config)[new] == value and old not in prefs.load(home.config)


def test_a_newer_preferences_file_is_neither_read_nor_put_aside(home: Home):
    p = prefs.path(home.config)
    p.write_text(f"version: {layouts.PREFERENCES.version + 1}\nwhen-away: wait\n")
    with pytest.raises(Refused, match="update claudestra"):
        prefs.load(home.config)
    with pytest.raises(Refused, match="update claudestra"):
        prefs.save(home.config, "when-away", "continue")
    assert p.is_file() and "wait" in p.read_text()


def test_a_newer_staff_file_or_open_items_file_is_refused_naming_the_update(home: Home):
    _trust(home, other=False)
    home.acting(HUMAN)
    _trust(home, other=False)
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"}, f"version: {layouts.STAFF.version + 1}\n")
    Context.current().refresh()
    t = Context.current().trust
    assert t.staff_file(A) is None and any("update claudestra" in e for e in t.errors)
    items_ops.path(home.config, A).parent.mkdir(parents=True, exist_ok=True)
    items_ops.path(home.config, A).write_text(f"version: {layouts.OPEN_ITEMS.version + 1}\nitems: []\n")
    with pytest.raises(Refused, match="update claudestra"):
        items_ops.read(home.config, A)


def test_a_machine_keeps_its_record_and_rewrites_it_only_when_it_changes(home: Home):
    assert migrate.keep_record(home.config, HERE, "1.0.0")
    p = migrate.record_path(home.config, HERE)
    written = p.stat().st_mtime_ns
    assert not migrate.keep_record(home.config, HERE, "1.0.0") and p.stat().st_mtime_ns == written
    assert migrate.read_record(home.config, HERE) == migrate.ours("1.0.0")
    assert migrate.keep_record(home.config, HERE, "1.0.1")
    assert migrate.read_record(home.config, HERE.upper())["claudestra"] == "1.0.1"


def test_any_command_leaves_this_machines_record(home: Home, as_the_user):
    _trust(home, other=False)
    r = run(app, ["preferences", "list"])
    assert r.exit_code == 0, r.output
    assert migrate.read_record(home.config, HERE)["reads"] == migrate.ours("x")["reads"]


@pytest.mark.parametrize("record", [None, 1, "current"])
def test_migrate_waits_for_every_other_machine_to_read_the_new_layout(home: Home, record):
    """No record from the other machine, or one that reads only the old layout, refuses the migration, naming the
    machine; once its record reads the new layout, the migration goes ahead."""
    _trust(home, version=1)
    home.acting(HUMAN)
    _trust(home, version=1)
    Context.current().refresh()
    if record is not None:
        reads = dict(migrate.ours("x")["reads"])
        if record == 1:
            reads["trust"] = 1
        p = migrate.record_path(home.config, OTHER)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump({"claudestra": "0.9.0", "reads": reads}))
    if record == "current":
        ConfigMigrate().perform()
        assert yaml.safe_load((home.config / "trust.yaml").read_text())["version"] == layouts.TRUST.version
        return
    with pytest.raises(Refused, match=f"(?i){OTHER}: .*update claudestra there"):
        ConfigMigrate().perform()
    assert yaml.safe_load((home.config / "trust.yaml").read_text())["version"] == 1


def test_a_migration_that_cannot_be_taken_is_one_line_at_a_terminal_and_config_migrate_says_why(
    home: Home, as_the_user, at_terminal
):
    _trust(home, version=1)
    r = run(app, ["preferences", "list"])
    assert r.exit_code == 0, r.output
    assert base.NOT_MIGRATED in r.stderr.splitlines() and OTHER not in r.stderr
    why = run(app, ["config", "migrate", "--dry-run"])
    assert why.exit_code == 1 and f"{OTHER}: no record of what it reads" in why.stderr


def test_a_migration_offered_before_a_command_says_whether_it_was_taken(home: Home, as_the_user, at_terminal):
    _trust(home, version=1)
    p = migrate.record_path(home.config, OTHER)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump({"claudestra": "0.9.0", "reads": dict(migrate.ours("x")["reads"])}))
    home.prompter.every("confirm", False)
    declined = run(app, ["preferences", "list"])
    assert declined.exit_code == 0 and "not migrated" in declined.stderr.splitlines()
    assert yaml.safe_load((home.config / "trust.yaml").read_text())["version"] == 1
    home.prompter.every("confirm", True)
    taken = run(app, ["preferences", "list"])
    assert taken.exit_code == 0 and "migrated" in taken.stderr.splitlines() and "not migrated" not in taken.stderr
    assert yaml.safe_load((home.config / "trust.yaml").read_text())["version"] == layouts.TRUST.version


def test_doctor_warns_while_another_machine_has_left_no_record(home: Home):
    _trust(home)
    home.acting(HUMAN)
    _trust(home)
    c = Context.current()
    c.refresh()
    [r] = doctor(c, ["config-sync"])
    assert r.status == checks.WARN and OTHER in r.detail and "synced" in r.detail
    migrate.keep_record(home.config, OTHER, "0.9.0")
    [r] = doctor(c, ["config-sync"])
    assert r.status == checks.PASS and "0.9.0" in r.detail
    _trust(home, other=False)
    c.refresh()
    [r] = doctor(c, ["config-sync"])
    assert r.status == checks.NA


def test_a_rule_written_as_a_phrase_is_moved_under_its_command_beside_what_the_command_holds(home: Home):
    """Version 3 of trust.yaml: each rule that covers one case of a command is read under that command, by the
    case's name, with the command's own departures kept, and is written so once migrated."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "mgr", {HERE: "~/w"})
    held = {old: {"allow": ["device"]} for old in layouts.V2_RULES}
    held["staff rotate"] = {"deny": ["manager"]}
    up, changed = layouts.TRUST.upgrade({"version": 2, "permissions": held})
    assert len(changed) == len(layouts.V2_RULES) and not set(layouts.V2_RULES) & set(up["permissions"])
    for name in layouts.V2_RULES.values():
        command = up["permissions"][name.command]
        assert (command["cases"][name.case] if name.case else command) == {"allow": ["device"]}
    assert up["permissions"]["staff rotate"]["deny"] == ["manager"]

    machines = {HERE: {"home": str(home.home), "machine_id": machine_id()}}
    home.trust(yaml.safe_dump({"version": 2, "machines": machines, "permissions": held}))
    home.acting(HUMAN)
    read = Context.current().trust.permissions
    moved, rotate = RuleName("trash purge", Case.MOVED_COPIES), RuleName("staff rotate")
    assert read[moved].allow == ["device"] and read[rotate].deny == ["manager"]
    migrated = run(app, ["config", "migrate", "-y"])
    assert migrated.exit_code == 0, migrated.output
    assert "permissions: purge moved copies becomes trash purge (moved copies)" in migrated.output
    raw = yaml.safe_load((home.config / "trust.yaml").read_text())
    assert raw["version"] == 3 and raw["permissions"]["trash purge"] == {
        "cases": {"moved copies": {"allow": ["device"]}}
    }
    assert raw["permissions"]["staff rotate"] == {
        "deny": ["manager"],
        "cases": {"scoped staffer": {"allow": ["device"]}},
    }
    assert raw["permissions"]["trash restore"] == {"cases": {"own folder": {"allow": ["device"]}}}
