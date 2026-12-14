"""Who may do what, as the user changes it in trust.yaml's `permissions` (docs/design.md §4): the section holds
only what differs from the defaults, the rules follow it, and what is fixed stays fixed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from claudestra.actions import permissions as perm
from claudestra.actions.machine import ChangeMachine
from claudestra.actions.permissions_change import ChangePermissions
from claudestra.actions.staff_autostart import StaffAutostart
from claudestra.actions.staff_scope import StaffScope
from claudestra.actions.tags import Changed, Tags
from claudestra.actions.trash_add import Trash
from claudestra.actions.trash_purge import Purge
from claudestra.actions.trash_restore import Restore
from claudestra.caller import Caller
from claudestra.cli import app
from claudestra.context import Context
from claudestra.errors import Refused
from claudestra.ops import trash as trash_ops
from claudestra.schema import Permission
from claudestra.session import Session
from claudestra.vocabulary import Relation, Scope

from conftest import HERE, HUMAN, A, B, C, D, Home, run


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
    ChangePermissions("allow", "session stop", "manager").perform()  # undoes the deny, adding no allow
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"]}}
    ChangePermissions("deny", "session stop", "manager").perform()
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
        ("allow", "no such thing", "device", "no rule"),
        ("allow", "purge moved copies", "device", "no rule 'purge moved copies'.*the command, `:` and"),
        ("allow", "staff rotate:no-such-case", "device-over-manager", "no rule"),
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
        Tags(Path("/home/far/lab"), Changed(add=["machine-bound"]), host="far").perform()
    Tags(home.folder("lab"), Changed(add=["machine-bound"])).perform()
    with pytest.raises(Refused, match="removing a tag is for the user"):
        Tags(home.folder("lab"), Changed(remove=["machine-bound"])).perform()
    with pytest.raises(Refused, match="device scope is for the user"):
        StaffScope(A, None).perform()


def test_purging_moved_copies_and_restoring_specialists_can_be_delegated(home: Home):
    c, w = _staff(home)
    home.acting(Caller("device", A, "dev", 1))
    with pytest.raises(Refused, match="trash purge:moved-copies is for the user"):
        Purge(trash_ops.Choice(moved=True)).authorize()
    with pytest.raises(Refused, match="trash purge is for the user"):
        Purge(trash_ops.Choice(older_than_days=1)).authorize()
    home.acting(HUMAN)
    ChangePermissions("allow", "trash purge:moved-copies", "device").perform()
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
    ChangePermissions("allow", "trash restore:own-folder", "manager").perform()
    assert _section(home) == {
        "trash purge": {"moved-copies": {"allow": ["device"]}},
        "trash restore": {"own-folder": {"allow": ["manager"]}},
    }
    home.acting(Caller("folder", B, "mgr", 1, folder=w))
    assert Restore(D[:8]).perform().lines


def test_check_reports_entries_it_cannot_apply():
    problems = perm.permission_problems(
        {
            "session stop": Permission(allow=["user-x"], deny=["user"]),
            "nope": Permission(allow=["device"]),
            "staff rotate:nope": Permission(allow=["device-over-manager"]),
            "session send": Permission(allow=["manager"]),
        }
    )
    assert any("stop: user-x cannot be allowed" in p for p in problems)
    assert any("never denied anything" in p for p in problems)
    assert sum("nope: no such rule" in p for p in problems) == 2
    assert any("send: manager cannot be allowed it; it can be given nothing" in p for p in problems)


def test_a_sub_rule_is_written_under_its_command_and_every_rule_under_what_it_covers(home: Home):
    """A case of a command with a rule of its own is kept under the command, by the case's name, beside the
    command's own departures; the comments say what the section means, what each rule covers and its default, and
    are written again with every change, whatever is put in their place."""
    _staff(home)
    ChangePermissions("allow", "staff rotate", "device-over-managed").perform()
    ChangePermissions("allow", "staff rotate:named-in-trust", "device-over-manager").perform()
    assert _section(home) == {
        "staff rotate": {"allow": ["device-over-managed"], "named-in-trust": {"allow": ["device-over-manager"]}}
    }
    assert Context.current().trust.permissions == {
        "staff rotate": Permission(allow=["device-over-managed"]),
        "staff rotate:named-in-trust": Permission(allow=["device-over-manager"]),
    }
    file = home.config / "trust.yaml"
    text = file.read_text()
    sub = perm.sub_rules()["staff rotate:named-in-trust"]
    assert "  # By default: device-over-unmanaged, manager, user.\n  staff rotate:\n" in text
    assert f"    # staff rotate, {sub.label}. By default: user.\n    named-in-trust:\n" in text
    note = text[: text.index("\npermissions:")]
    for relation in Relation.named():
        if relation is not Relation.USER:
            assert f"#   {relation.slug} " in note and relation.meaning in note
    assert "`allow` lists who may" in note and "`deny` who may not" in note

    file.write_text(text.replace("# By default", "# Written by hand"))
    ChangePermissions("reset", "staff rotate", "device-over-managed").perform()
    assert "Written by hand" not in file.read_text()
    assert _section(home) == {"staff rotate": {"named-in-trust": {"allow": ["device-over-manager"]}}}
    ChangePermissions("reset", "staff rotate:named-in-trust").perform()
    assert _section(home) == {} and "`allow` lists who may" not in file.read_text()


def test_every_rule_can_be_said_above_its_entry():
    for name in perm.matrix():
        assert "By default: " in perm.described(name)
    assert perm.described("no such rule") is None and perm.described(A) is None


def test_the_list_puts_a_sub_rule_under_its_command_with_what_it_covers(home: Home):
    _staff(home)
    shown = run(app, ["permissions", "list"]).output.splitlines()
    subs = perm.sub_rules()
    for name, sub in subs.items():
        (row,) = [i for i, line in enumerate(shown) if line.startswith(f"  :{sub.key}  {sub.label}")]
        above = next(line for line in reversed(shown[:row]) if not line.startswith("  :"))
        assert above.startswith(sub.parent), name
    actions = json.loads(run(app, ["permissions", "list", "--json"]).output)["actions"]
    assert {name: (a["parent"], a["key"], a["label"]) for name, a in actions.items() if "parent" in a} == {
        name: (sub.parent, sub.key, sub.label) for name, sub in subs.items()
    }


def test_the_table_edits_permissions_as_allow_deny_and_reset_would_once_it_is_applied(home: Home):
    """`permissions edit` asks through one table of every rule; each switch changed is the change `permissions
    allow`, `deny` or `reset` makes, shown and confirmed before anything is written, several to one rule among
    them."""
    home.acting(HUMAN)
    ChangePermissions("deny", "session stop", "manager").perform()
    home.prompter.terminal = True
    wanted = {
        ("session stop", "manager"): True,  # back to its default
        ("staff rotate", "device-over-managed"): True,
        ("staff rotate", "manager"): False,
        ("staff rotate:named-in-trust", "device-over-manager"): True,
        ("trash purge:moved-copies", "kind:device"): True,
    }
    home.prompter.answer(wanted, True)
    r = run(app, ["permissions", "edit"])
    assert r.exit_code == 0, r.output
    asked = home.prompter.asked[0]
    rows = {row.key: row for row in asked.rows}
    assert list(rows) == list(perm.matrix())  # every rule, a sub-rule after its command
    assert [c.key for c in asked.switch_columns][:2] == ["user", "manager"] and "kind:device" in rows["tags"].switches
    stop, purge = rows["session stop"].switches, rows["trash purge"].switches
    assert (stop["manager"].on, stop["manager"].default, stop["manager"].fixed) == (False, True, False)
    assert stop["user"].fixed and stop["login-over-autostart"].fixed  # never taken away, and never given
    assert purge["user"].fixed and purge["kind:device"].fixed and not rows["audit --fix"].switches
    assert not rows["trash purge:moved-copies"].switches["kind:device"].fixed
    for said in (
        "trust.yaml: manager on session stop back to the default",
        "trust.yaml: staff rotate: deny manager, unlike the default",
        "changed   permissions allow 'trash purge:moved-copies' device",
    ):
        assert said in r.output, said
    assert home.prompter.asked[1].message.startswith(
        "Go ahead with permissions reset 'session stop' manager, permissions allow 'staff rotate' device-over-managed"
    )
    assert _section(home) == {
        "staff rotate": {
            "allow": ["device-over-managed"],
            "deny": ["manager"],
            "named-in-trust": {"allow": ["device-over-manager"]},
        },
        "trash purge": {"moved-copies": {"allow": ["device"]}},
    }


def test_a_table_left_or_not_confirmed_changes_nothing_and_it_is_the_users_at_a_terminal(home: Home):
    home.acting(HUMAN)
    before = (home.config / "trust.yaml").read_text()
    refused = run(app, ["permissions", "edit"])  # no terminal
    assert refused.exit_code == 1 and "only at a terminal" in refused.output
    assert "`claudestra permissions allow`, `deny` and `reset`" in refused.output
    home.prompter.terminal = True
    home.prompter.answer(None, {}, {("session stop", "manager"): False}, False)
    assert run(app, ["permissions", "edit"]).exit_code == 130  # escape
    assert "nothing to change" in run(app, ["permissions", "edit"]).output  # applied with nothing changed
    unconfirmed = run(app, ["permissions", "edit"])
    assert unconfirmed.exit_code == 1 and "nothing changed" in unconfirmed.output
    assert (home.config / "trust.yaml").read_text() == before
    home.prompter.settled()
    home.prompter.terminal = False  # a session has none
    home.acting(Caller("device", A, "dev", 1))
    by_a_session = run(app, ["permissions", "edit"])
    assert by_a_session.exit_code == 1 and "permissions is for the user" in by_a_session.output
