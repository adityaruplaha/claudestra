"""Who may do what, as the user changes it in trust.yaml's `permissions` (docs/design.md §4): the section holds
only what differs from the defaults, the rules follow it, and what is fixed stays fixed."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from claudestra.actions import permissions as perm
from claudestra.actions.machine import ChangeMachine
from claudestra.actions.permissions_change import ChangePermissions
from claudestra.actions.staff_autostart import StaffAutostart
from claudestra.actions.staff_scope import StaffScope
from claudestra.actions.tags import Tags
from claudestra.actions.trash_add import Trash
from claudestra.actions.trash_purge import Purge
from claudestra.actions.trash_restore import Restore
from claudestra.caller import Caller
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.ops import trash as trash_ops
from claudestra.schema import Permission
from claudestra.session import Session
from claudestra.vocabulary import Relation, Scope

from conftest import HERE, HUMAN, A, B, C, D, Home


def _staff(home: Home):
    """A a device scope, B a manager over ~/w, C a specialist under it; acting as the user."""
    home.transcript(A, home.folder("d"))
    home.staff_file(A, "dev", {HERE: "~/d"})
    w = home.folder("w")
    home.transcript(B, w)
    home.staff_file(B, "mgr", {HERE: "~/w"})
    home.transcript(C, home.folder("w/sub"))
    home.staff_file(C, "spec", {HERE: "~/w/sub"})
    c = home.acting(HUMAN)
    StaffScope(A, Scope.DEVICE).perform()
    StaffScope(B, Scope.FOLDER).perform()
    return c, w


def _section(home: Home) -> dict:
    return yaml.safe_load((home.config / "trust.yaml").read_text()).get("permissions", {})


def test_the_section_holds_only_what_differs_from_the_defaults(home: Home):
    _staff(home)
    ChangePermissions("allow", "session stop", "device-over-managed").perform()
    ChangePermissions("deny", "session stop", "manager").perform()
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"], "deny": ["manager"]}}
    allow_back = ChangePermissions("allow", "session stop", "manager")  # undoes the deny rather than adding an allow
    allow_back.perform()
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"]}}
    allow_back.undo()
    assert _section(home)["session stop"]["deny"] == ["manager"]
    ChangePermissions("reset", "session stop", "manager").perform()
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"]}}
    ChangePermissions("reset").perform()
    assert _section(home) == {} and "\npermissions:" not in (home.config / "trust.yaml").read_text()
    with pytest.raises(Refused, match="no permissions that differ"):
        ChangePermissions("reset").perform()


@pytest.mark.parametrize(
    ("mode", "key", "who", "why"),
    [
        ("allow", "session stop", "user", "allowed it already"),
        ("deny", "session stop", "user", "never denied anything"),
        ("deny", "session stop", "device-over-device", "is not allowed it"),
        ("allow", "session send", "device-over-manager", "can be given nothing"),
        ("allow", "staff scope", "device-over-device", "cannot be allowed"),
        ("allow", "machine", "device", "can be given nothing"),
        ("allow", "session fetch", "device", "can be given nothing"),
        ("allow", "session start", "login-over-autostart", "allowed it already"),
        ("allow", "session stop", "login-over-autostart", "cannot be allowed"),
        ("allow", "permissions", "device", "fixed: the user"),
        ("allow", "no such thing", "device", "no action"),
        ("reset", "session stop", None, "default rule already"),
    ],
)
def test_what_cannot_be_changed_is_refused(home: Home, mode, key, who, why):
    _staff(home)
    with pytest.raises(Refused, match=why):
        ChangePermissions(mode, key, who).perform()


def test_changing_the_rules_is_the_users_alone(home: Home):
    c, _ = _staff(home)
    home.acting(Caller("device", A, "dev", 1))
    with pytest.raises(Refused, match="permissions is for the user"):
        ChangePermissions("allow", "session stop", "device-over-managed").perform()


def test_the_rules_follow_the_overrides(home: Home):
    c, w = _staff(home)
    rules = perm.matrix()
    assert Relation.MANAGER in rules["session stop"].effective("session stop")
    ChangePermissions("deny", "session stop", "manager").perform()
    ChangePermissions("allow", "session stop", "device-over-managed").perform()
    assert rules["session stop"].effective("session stop") == {
        Relation.USER,
        Relation.D_MANAGER,
        Relation.D_UNMANAGED,
        Relation.D_MANAGED,
    }
    c = home.acting(Caller("folder", B, "mgr", 1, folder=w))
    with pytest.raises(Refused, match="relation to it is manager; session stop needs one of"):
        perm.require_on_session("session stop", c.subject, Session(C), rules["session stop"].effective("session stop"))
    c = home.acting(Caller("device", A, "dev", 1))
    perm.require_on_session("session stop", c.subject, Session(C), rules["session stop"].effective("session stop"))


def test_a_device_scope_takes_over_trust_changes_the_user_delegates(home: Home):
    c, _ = _staff(home)
    ChangeMachine(add=True, host="far", home=Path("/home/far"), machine_id="abc").perform()
    ChangePermissions("allow", "staff scope", "device-over-manager").perform()
    ChangePermissions("allow", "staff scope", "device-over-managed").perform()
    ChangePermissions("allow", "staff scope", "device-over-unmanaged").perform()
    ChangePermissions("allow", "staff autostart", "device-over-manager").perform()
    ChangePermissions("allow", "tags", "device").perform()
    home.acting(Caller("device", A, "dev", 1))
    StaffScope(B, None).perform()
    assert Context.current().trust.scope(B) is None
    StaffScope(B, Scope.FOLDER).perform()  # B is now a specialist no manager holds: device-over-unmanaged
    StaffScope(C, Scope.FOLDER).perform()  # under B's folder, a managed specialist
    assert Context.current().trust.scope(C) == "folder"
    with pytest.raises(Refused, match="device scope is for the user"):
        StaffScope(B, Scope.DEVICE).perform()
    StaffAutostart(B, add=True).perform()
    with pytest.raises(Refused, match="for its own machine"):
        Tags(Path("/home/far/lab"), add=["machine-bound"], host="far").perform()
    Tags(home.folder("lab"), add=["machine-bound"]).perform()
    with pytest.raises(Refused, match="removing a tag is for the user"):
        Tags(home.folder("lab"), remove=["machine-bound"]).perform()
    with pytest.raises(Refused, match="device scope is for the user"):
        StaffScope(A, None).perform()


def test_purging_moved_copies_and_restoring_specialists_can_be_delegated(home: Home):
    c, w = _staff(home)
    home.acting(Caller("device", A, "dev", 1))
    with pytest.raises(Refused, match="purge moved copies is for the user"):
        Purge(trash_ops.Choice(moved=True)).authorize()
    with pytest.raises(Refused, match="trash purge is for the user"):
        Purge(trash_ops.Choice(older_than_days=1)).authorize()
    home.acting(HUMAN)
    ChangePermissions("allow", "purge moved copies", "device").perform()
    home.acting(Caller("device", A, "dev", 1))
    Purge(trash_ops.Choice(moved=True)).authorize()
    with pytest.raises(Refused, match="trash purge is for the user"):
        Purge(trash_ops.Choice(older_than_days=1)).authorize()  # any other purge stays the user's

    home.acting(HUMAN)
    home.transcript(D, home.folder("w/x"))
    Context.current().refresh()
    Trash(Session(D), recent_minutes=0).perform()
    home.acting(Caller("folder", B, "mgr", 1, folder=w))
    with pytest.raises(Refused, match="restore is for"):
        Restore(D[:8]).perform()
    home.acting(HUMAN)
    ChangePermissions("allow", "restore a specialist", "manager").perform()
    home.acting(Caller("folder", B, "mgr", 1, folder=w))
    assert Restore(D[:8]).perform().lines


def test_check_reports_entries_it_cannot_apply():
    problems = perm.permission_problems(
        {
            "session stop": Permission(allow=["user-x"], deny=["user"]),
            "nope": Permission(allow=["device"]),
            "session send": Permission(allow=["manager"]),
        }
    )
    assert any("stop: user-x cannot be allowed" in p for p in problems)
    assert any("never denied anything" in p for p in problems)
    assert any("nope: no such action" in p for p in problems)
    assert any("send: manager cannot be allowed it; it can be given nothing" in p for p in problems)
