"""Who may do what, as the user changes it in trust.yaml's `permissions` (docs/design.md §4): the section holds
only what differs from the defaults, the rules follow it, and what is fixed stays fixed."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from claudestra.actions import permissions as perm
from claudestra.actions.purge import Purge
from claudestra.actions.restore import Restore
from claudestra.actions.trust_autostart import TrustAutostart
from claudestra.actions.trust_grant import TrustGrant
from claudestra.actions.trust_machine import TrustMachine
from claudestra.actions.trust_permissions import TrustPermissions
from claudestra.actions.trust_revoke import TrustRevoke
from claudestra.actions.trust_tag import TrustTag
from claudestra.caller import Caller, Refused
from claudestra.context import Context
from claudestra.ops import trash as trash_ops
from claudestra.session import Session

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
    TrustGrant(A, "device").perform()
    TrustGrant(B, "folder").perform()
    return c, w


def _section(home: Home) -> dict:
    return yaml.safe_load((home.config / "trust.yaml").read_text()).get("permissions", {})


def test_the_section_holds_only_what_differs_from_the_defaults(home: Home):
    _staff(home)
    TrustPermissions("allow", "stop", "device-over-managed").perform()
    TrustPermissions("deny", "stop", "manager").perform()
    assert _section(home) == {"stop": {"allow": ["device-over-managed"], "deny": ["manager"]}}
    allow_back = TrustPermissions("allow", "stop", "manager")  # undoes the deny rather than adding an allow
    allow_back.perform()
    assert _section(home) == {"stop": {"allow": ["device-over-managed"]}}
    allow_back.undo()
    assert _section(home)["stop"]["deny"] == ["manager"]
    TrustPermissions("reset", "stop", "manager").perform()
    assert _section(home) == {"stop": {"allow": ["device-over-managed"]}}
    TrustPermissions("reset").perform()
    assert _section(home) == {} and "permissions" not in (home.config / "trust.yaml").read_text()
    with pytest.raises(Refused, match="no permissions that differ"):
        TrustPermissions("reset").perform()


@pytest.mark.parametrize(
    ("mode", "key", "who", "why"),
    [
        ("allow", "stop", "user", "allowed it already"),
        ("deny", "stop", "user", "never denied anything"),
        ("deny", "stop", "device-over-device", "is not allowed it"),
        ("allow", "send", "device-over-manager", "can be given nothing"),
        ("allow", "trust grant", "device-over-device", "cannot be allowed"),
        ("allow", "trust machine", "device", "can be given nothing"),
        ("allow", "fetch", "device", "can be given nothing"),
        ("allow", "start", "login-over-autostart", "allowed it already"),
        ("allow", "stop", "login-over-autostart", "cannot be allowed"),
        ("allow", "trust permissions", "device", "fixed: the user"),
        ("allow", "no such thing", "device", "no action"),
        ("reset", "stop", None, "default rule already"),
    ],
)
def test_what_cannot_be_changed_is_refused(home: Home, mode, key, who, why):
    _staff(home)
    with pytest.raises(Refused, match=why):
        TrustPermissions(mode, key, who).perform()


def test_changing_the_rules_is_the_users_alone(home: Home):
    c, _ = _staff(home)
    c._subject = Caller("device", A, "dev", 1)
    with pytest.raises(Refused, match="trust permissions is for the user"):
        TrustPermissions("allow", "stop", "device-over-managed").perform()


def test_the_rules_follow_the_overrides(home: Home):
    c, w = _staff(home)
    rules = perm.matrix()
    assert perm.MANAGER in rules["stop"].effective("stop")
    TrustPermissions("deny", "stop", "manager").perform()
    TrustPermissions("allow", "stop", "device-over-managed").perform()
    assert rules["stop"].effective("stop") == {perm.USER, perm.D_MANAGER, perm.D_UNMANAGED, perm.D_MANAGED}
    c._subject = Caller("folder", B, "mgr", 1, folder=w)
    with pytest.raises(Refused, match="relation to it is manager; stop needs one of"):
        perm.require_on_session("stop", c.subject, Session(C), rules["stop"].effective("stop"))
    c._subject = Caller("device", A, "dev", 1)
    perm.require_on_session("stop", c.subject, Session(C), rules["stop"].effective("stop"))


def test_a_device_scope_takes_over_trust_changes_the_user_delegates(home: Home):
    c, _ = _staff(home)
    TrustMachine(add=True, host="far", home=Path("/home/far"), machine_id="abc").perform()
    TrustPermissions("allow", "trust revoke", "device-over-manager").perform()
    TrustPermissions("allow", "trust grant", "device-over-managed").perform()
    TrustPermissions("allow", "trust grant", "device-over-unmanaged").perform()
    TrustPermissions("allow", "trust autostart", "device-over-manager").perform()
    TrustPermissions("allow", "trust tag", "device").perform()
    c._subject = Caller("device", A, "dev", 1)
    TrustRevoke(B).perform()
    assert Context.current().trust.scope(B) is None
    TrustGrant(B, "folder").perform()  # B is now a specialist no manager holds: device-over-unmanaged
    TrustGrant(C, "folder").perform()  # under B's folder, a managed specialist
    assert Context.current().trust.scope(C) == "folder"
    with pytest.raises(Refused, match="granting device scope is for the user"):
        TrustGrant(B, "device").perform()
    TrustAutostart(B, add=True).perform()
    with pytest.raises(Refused, match="for its own machine"):
        TrustTag(Path("/home/far/lab"), True, ["machine-bound"], host="far").perform()
    TrustTag(home.folder("lab"), True, ["machine-bound"]).perform()
    with pytest.raises(Refused, match="removing a tag is for the user"):
        TrustTag(home.folder("lab"), False, ["machine-bound"]).perform()
    with pytest.raises(Refused, match="may not trust revoke itself|a session may not trust revoke itself"):
        TrustRevoke(A).perform()


def test_purging_moved_copies_and_restoring_specialists_can_be_delegated(home: Home):
    c, w = _staff(home)
    c._subject = Caller("device", A, "dev", 1)
    with pytest.raises(Refused, match="purge moved copies is for the user"):
        Purge(trash_ops.Choice(moved=True)).authorize()
    with pytest.raises(Refused, match="purge is for the user"):
        Purge(trash_ops.Choice(older_than_days=1)).authorize()
    c._subject = HUMAN
    TrustPermissions("allow", "purge moved copies", "device").perform()
    c._subject = Caller("device", A, "dev", 1)
    Purge(trash_ops.Choice(moved=True)).authorize()
    with pytest.raises(Refused, match="purge is for the user"):
        Purge(trash_ops.Choice(older_than_days=1)).authorize()  # any other purge stays the user's

    c._subject = HUMAN
    home.transcript(D, home.folder("w/x"))
    Context.current().refresh()
    Session(D).trash(0).perform()
    c._subject = Caller("folder", B, "mgr", 1, folder=w)
    with pytest.raises(Refused, match="restore is for"):
        Restore(D[:8]).perform()
    c._subject = HUMAN
    TrustPermissions("allow", "restore a specialist", "manager").perform()
    c._subject = Caller("folder", B, "mgr", 1, folder=w)
    assert Restore(D[:8]).perform()


def test_check_reports_entries_it_cannot_apply():
    problems = perm.permission_problems(
        {"stop": {"allow": ["user-x"], "deny": ["user"]}, "nope": {"allow": ["device"]}, "send": {"allow": ["manager"]}}
    )
    assert any("stop: user-x cannot be allowed" in p for p in problems)
    assert any("never denied anything" in p for p in problems)
    assert any("nope: no such action" in p for p in problems)
    assert any("send: manager cannot be allowed it; it can be given nothing" in p for p in problems)
