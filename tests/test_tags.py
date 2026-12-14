"""Tags on folders and sessions (docs/design.md §5), and trust.yaml's layout version (docs/architecture.md §6.1): what each
tag refuses and to whom, how a session's tags combine, and the migration from version 1."""

from __future__ import annotations

import pytest
import yaml

from claudestra import config, layouts, portable
from claudestra.actions.config_migrate import ConfigMigrate
from claudestra.actions.session_summary import Summary
from claudestra.actions.staff_rotate import Rotate
from claudestra.actions.staff_scope import StaffScope
from claudestra.actions.tags import Changed, Tags
from claudestra.actions.trash_add import Trash
from claudestra.actions.trash_purge import Purge
from claudestra.caller import Caller
from claudestra.context import Context
from claudestra.errors import Refused, Unchanged
from claudestra.ops import trash as trash_ops
from claudestra.schema import Permission
from claudestra.session import Session, Staffer
from claudestra.vocabulary import RuleName, Scope

from conftest import HERE, HUMAN, A, B, C, D, Home


def _setup(home: Home):
    """A device scope A in ~/d, a manager B over ~/w, and C, a session off the staff in ~/w/lab; as the user."""
    home.transcript(A, home.folder("d"))
    home.staff_file(A, "dev", {HERE: "~/d"})
    w = home.folder("w")
    home.transcript(B, w)
    home.staff_file(B, "mgr", {HERE: "~/w"})
    home.transcript(C, home.folder("w/lab"))
    c = home.acting(HUMAN)
    StaffScope(A, Scope.DEVICE).perform()
    StaffScope(B, Scope.FOLDER).perform()
    return c, w


def test_a_sessions_tags_are_its_own_and_its_folders(home: Home):
    _setup(home)
    Tags(home.folder("w"), Changed(add=["machine-bound"])).perform()
    Tags(C, Changed(add=["no-purge"])).perform()
    assert Session(C).tags == {"machine-bound", "no-purge"}
    assert Session(B).tags == {"machine-bound"} and not Session(A).tags
    raw = yaml.safe_load((home.config / "trust.yaml").read_text())
    assert raw["version"] == layouts.TRUST.version and raw["sessions"][C] == {"tags": ["no-purge"]}
    with pytest.raises(Unchanged, match="is tagged machine-bound already"):
        Tags(home.folder("w"), Changed(add=["machine-bound"])).perform()
    Tags(C, Changed(remove=["no-purge"])).perform()
    assert C not in yaml.safe_load((home.config / "trust.yaml").read_text())["sessions"]


def test_no_trash_leaves_trashing_to_the_user(home: Home):
    c, _ = _setup(home)
    Tags(home.folder("w/lab"), Changed(add=["no-trash"])).perform()
    home.acting(Caller("device", A, "dev", 1))
    with pytest.raises(Refused, match="trashing of a session tagged no-trash is for the user"):
        Trash(Session(C), recent_minutes=0).perform()
    home.acting(HUMAN)
    assert Trash(Session(C), recent_minutes=0).perform()  # the user may; a tagged folder is no longer refused outright


def test_rotating_in_a_tagged_folder_needs_no_trash_to_be_absent(home: Home):
    c, w = _setup(home)
    home.staff_file(C, "spec", {HERE: "~/w/lab"})
    Context.current().refresh()
    Tags(home.folder("w"), Changed(add=["folder-bound"])).perform()
    home.acting(Caller("folder", B, "mgr", 1, folder=w))
    Rotate(Staffer.find(C), prompt="brief", reason="r").authorize()  # folder-bound alone: fine
    home.acting(HUMAN)
    Tags(home.folder("w"), Changed(add=["no-trash"])).perform()
    home.acting(Caller("folder", B, "mgr", 1, folder=w))
    with pytest.raises(Refused, match="tagged no-trash is for the user"):
        Rotate(Staffer.find(C), prompt="brief", reason="r").authorize()


def test_no_purge_keeps_an_entry_from_bulk_purges(home: Home):
    c, _ = _setup(home)
    Tags(C, Changed(add=["no-purge"])).perform()
    entry = Trash(Session(C), recent_minutes=0).perform()
    assert trash_ops.manifest(entry).tags == ["no-purge"]
    assert entry not in trash_ops.purgeable(c.fs, trash_ops.Choice(older_than_days=1))
    assert trash_ops.purgeable(c.fs, trash_ops.Choice(names=(entry.name,))) == [entry]
    Purge(trash_ops.Choice(names=(entry.name,))).perform()
    assert not entry.exists()


def test_a_conversation_is_read_by_those_above_it_and_its_peers(home: Home):
    """summary and peek: the user, whoever is above the session in the chain of command, and its peers."""
    e, f = "eeeeeeee-5555-4555-8555-555555555555", "ffffffff-6666-4666-8666-666666666666"
    c, w = _setup(home)
    v = home.folder("v")
    home.staff_file(C, "c", {HERE: "~/w/lab"})  # its transcript is there already
    for sid, name, rel in ((D, "d", "w/d"), (e, "mgr2", "v"), (f, "f", "v/f")):
        home.transcript(sid, home.folder(rel))
        home.staff_file(sid, name, {HERE: f"~/{rel}"})
    Context.current().refresh()
    StaffScope(e, Scope.FOLDER).perform()
    readers = {
        "its manager": Caller("folder", B, "mgr", 1, folder=w),
        "the device scope": Caller("device", A, "dev", 1),
        "a peer specialist": Caller("unscoped", D, "d", 1),
    }
    for who in readers.values():
        home.acting(who)
        Summary(Session(C)).perform()
    home.acting(Caller("folder", e, "mgr2", 1, folder=v))  # managers are each other's peers
    Summary(Session(B)).perform()
    for who in (Caller("unscoped", C, "c", 1), Caller("unscoped", f, "f", 1)):  # below it; under another manager
        home.acting(who)
        with pytest.raises(Refused, match="whoever is above it in the chain of command, and its peers"):
            Summary(Session(B if who.session == C else C)).perform()


def test_an_older_trust_yaml_is_read_and_changes_only_after_its_migration(home: Home):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "mgr", {HERE: "~/w"})
    home.acting(HUMAN)
    home.trust(
        f"version: 1\nmachines:\n  {HERE}:\n    home: {home.home}\n    machine_id: {portable.machine_id()}\n"
        f"    protected:\n      - ~/lab\npermissions:\n  trust protect:\n    allow: [device]\n"
    )
    Context.current().refresh()
    t = Context.current().trust
    assert config.TRUST.read(t.trust_file).version == 1 and t.tags(home.home / "lab" / "x") == {
        "folder-bound",
        "no-trash",
    }
    assert t.permissions == {RuleName("tags"): Permission(allow=["device"])}
    with pytest.raises(Refused, match="config migrate"):
        StaffScope(A, Scope.FOLDER).perform()
    m = ConfigMigrate()
    m.check()
    assert any("protected becomes tags folder-bound, no-trash" in line for line in m.plan().lines)
    m.perform()
    raw = yaml.safe_load((home.config / "trust.yaml").read_text())
    assert raw["version"] == layouts.TRUST.version
    assert raw["machines"][HERE]["protected"] == [{"folder": "~/lab", "tags": ["folder-bound", "no-trash"]}]
    assert raw["permissions"] == {"tags": {"allow": ["device"]}}
    StaffScope(A, Scope.FOLDER).perform()
    with pytest.raises(Unchanged, match="every config file is in the layout"):
        ConfigMigrate().perform()


def test_migrate_rewrites_the_staff_files_claudestra_did_not_write(home: Home):
    """A staff file written by hand is rewritten in claudestra's layout from what it says, its comments dropped and
    the plan saying so; undone, it is as it was; and once every one is claudestra's, there is nothing to migrate."""
    from claudestra.ops.inspect import config_report

    home.transcript(A, home.folder("w"))
    f = home.staff_file(A, "one", {HERE: "~/w"}, f"history:\n  - session: {B}\n    rotated: '2026-11-01'\n")
    f.write_text("# my notes on this staffer\n" + f.read_text())
    home.acting(HUMAN)

    def warned() -> list[str]:
        c = Context.current()
        return [w for w in config_report(c.fs, c.trust, HERE)[1] if "not written by claudestra" in w]

    assert warned() and "config migrate" in warned()[0]
    m = ConfigMigrate()
    m.check()
    assert m.plan().lines == [f"staff.d/{A}.yaml (one): rewritten in claudestra's layout; its comments go"]
    m.perform()
    assert f.read_text().startswith(config.STAFF.header) and "my notes" not in f.read_text()
    raw = yaml.safe_load(f.read_text())
    assert raw == {
        "name": "one",
        "folder": {HERE: "~/w"},
        "description": "test staffer",
        "history": [{"session": B, "rotated": "2026-11-01"}],
    }
    assert not warned()
    with pytest.raises(Unchanged, match="every config file is in the layout"):
        ConfigMigrate().perform()


def test_a_newer_trust_yaml_is_refused(home: Home):
    home.trust("version: 99\n")
    t = home.context().trust
    assert any("version 99" in e and "update claudestra" in e for e in t.errors)
