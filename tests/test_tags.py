"""Tags on folders and sessions (docs/design.md §5), and trust.yaml's layout version (docs/architecture.md §6.1): what each
tag refuses and to whom, how a session's tags combine, and the migration from version 1."""

from __future__ import annotations

import pytest
import yaml

from claudestra import portable
from claudestra.actions.purge import Purge
from claudestra.actions.trust_grant import TrustGrant
from claudestra.actions.trust_migrate import TrustMigrate
from claudestra.actions.trust_tag import TrustTag
from claudestra.caller import Caller, Refused
from claudestra.context import Context
from claudestra.ops import trash as trash_ops
from claudestra.session import Session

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
    TrustGrant(A, "device").perform()
    TrustGrant(B, "folder").perform()
    return c, w


def test_a_sessions_tags_are_its_own_and_its_folders(home: Home):
    _setup(home)
    TrustTag(home.folder("w"), True, ["machine-bound"]).perform()
    TrustTag(C, True, ["no-purge"]).perform()
    assert Session(C).tags == {"machine-bound", "no-purge"}
    assert Session(B).tags == {"machine-bound"} and not Session(A).tags
    raw = yaml.safe_load((home.config / "trust.yaml").read_text())
    assert raw["version"] == 2 and raw["sessions"][C] == {"tags": ["no-purge"]}
    with pytest.raises(Refused, match="already tagged machine-bound"):
        TrustTag(home.folder("w"), True, ["machine-bound"]).perform()
    TrustTag(C, False, ["no-purge"]).perform()
    assert C not in yaml.safe_load((home.config / "trust.yaml").read_text())["sessions"]


def test_no_trash_leaves_trashing_to_the_user(home: Home):
    c, _ = _setup(home)
    TrustTag(home.folder("w/lab"), True, ["no-trash"]).perform()
    c._subject = Caller("device", A, "dev", 1)
    with pytest.raises(Refused, match="trashing of a session tagged no-trash is for the user"):
        Session(C).trash(0).perform()
    c._subject = HUMAN
    assert Session(C).trash(0).perform()  # the user may; a tagged folder is no longer refused outright


def test_rotating_in_a_tagged_folder_needs_no_trash_to_be_absent(home: Home):
    c, w = _setup(home)
    home.staff_file(C, "spec", {HERE: "~/w/lab"})
    Context.current().refresh()
    TrustTag(home.folder("w"), True, ["folder-bound"]).perform()
    c._subject = Caller("folder", B, "mgr", 1, folder=w)
    Context.current().staffer(C).rotate("claude", "brief", reason="r").authorize()  # folder-bound alone: fine
    c._subject = HUMAN
    TrustTag(home.folder("w"), True, ["no-trash"]).perform()
    c._subject = Caller("folder", B, "mgr", 1, folder=w)
    with pytest.raises(Refused, match="tagged no-trash is for the user"):
        Context.current().staffer(C).rotate("claude", "brief", reason="r").authorize()


def test_no_purge_keeps_an_entry_from_bulk_purges(home: Home):
    c, _ = _setup(home)
    TrustTag(C, True, ["no-purge"]).perform()
    entry = Session(C).trash(0).perform()
    assert portable.read_manifest(entry)["tags"] == ["no-purge"]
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
    TrustGrant(e, "folder").perform()
    readers = {
        "its manager": Caller("folder", B, "mgr", 1, folder=w),
        "the device scope": Caller("device", A, "dev", 1),
        "a peer specialist": Caller("unscoped", D, "d", 1),
    }
    for who in readers.values():
        c._subject = who
        Session(C).summary().perform()
    c._subject = Caller("folder", e, "mgr2", 1, folder=v)  # managers are each other's peers
    Session(B).summary().perform()
    for who in (Caller("unscoped", C, "c", 1), Caller("unscoped", f, "f", 1)):  # below it; under another manager
        c._subject = who
        with pytest.raises(Refused, match="whoever is above it in the chain of command, and its peers"):
            Session(B if who.session == C else C).summary().perform()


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
    assert t.version == 1 and t.tags(home.home / "lab" / "x") == {"folder-bound", "no-trash"}
    assert t.permissions == {"trust tag": {"allow": ["device"]}}
    with pytest.raises(Refused, match="trust migrate"):
        TrustGrant(A, "folder").perform()
    m = TrustMigrate()
    m.check()
    assert any("protected becomes tags folder-bound, no-trash" in line for line in m.describe())
    m.perform()
    raw = yaml.safe_load((home.config / "trust.yaml").read_text())
    assert raw["version"] == 2
    assert raw["machines"][HERE]["protected"] == [{"folder": "~/lab", "tags": ["folder-bound", "no-trash"]}]
    assert raw["permissions"] == {"trust tag": {"allow": ["device"]}}
    TrustGrant(A, "folder").perform()
    with pytest.raises(Refused, match="already version 2"):
        TrustMigrate().perform()


def test_a_newer_trust_yaml_is_refused(home: Home):
    home.trust("version: 99\n")
    t = Context(home.home, home.config).trust
    assert any("version 99" in e and "update claudestra" in e for e in t.errors)
