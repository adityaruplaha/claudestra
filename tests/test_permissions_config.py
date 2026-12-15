"""Who may do what, as the user changes it in trust.yaml's `permissions` (docs/design.md §4): the section holds
only what differs from the defaults, the rules follow it, and what is fixed stays fixed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from claudestra import portable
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
from claudestra.vocabulary import Case, Relation, RuleName, Scope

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
    ChangePermissions("allow", RuleName("session stop"), "device-over-managed").perform()
    ChangePermissions("deny", RuleName("session stop"), "manager").perform()
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"], "deny": ["manager"]}}
    ChangePermissions("allow", RuleName("session stop"), "manager").perform()  # undoes the deny, adding no allow
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"]}}
    ChangePermissions("deny", RuleName("session stop"), "manager").perform()
    ChangePermissions("reset", RuleName("session stop"), "manager").perform()
    assert _section(home) == {"session stop": {"allow": ["device-over-managed"]}}
    ChangePermissions("reset").perform()
    assert _section(home) == {} and "\npermissions:" not in (home.config / "trust.yaml").read_text()
    with pytest.raises(Refused, match="no permissions that differ"):
        ChangePermissions("reset").perform()


@pytest.mark.parametrize(
    ("mode", "command", "case", "who", "why"),
    [
        ("allow", "session stop", None, "user", "allowed it already"),
        ("deny", "session stop", None, "user", "never denied anything"),
        ("deny", "session stop", None, "device-over-device", "is not allowed it"),
        ("allow", "session send", None, "device-over-manager", "can be given nothing"),
        ("allow", "staff scope", None, "device-over-device", "cannot be allowed"),
        ("allow", "machine", None, "device", "can be given nothing"),
        ("allow", "session fetch", None, "device", "can be given nothing"),
        ("allow", "session start", "autostart", "login-over-autostart", "allowed it already"),
        ("allow", "session start", None, "login-over-autostart", "cannot be allowed"),
        ("allow", "session stop", None, "login-over-autostart", "cannot be allowed"),
        ("deny", "session start", "autostart", "login-over-autostart", "cannot be denied"),
        ("allow", "--claude", None, "device", "can be given nothing"),
        ("deny", "--claude", None, "login", "cannot be denied"),
        ("deny", "autostart", None, "login", "cannot be denied"),
        ("allow", "autostart", None, "manager", "cannot be allowed.*it can be given device$"),
        ("allow", "autostart", None, "specialist", "cannot be allowed.*it can be given device$"),
        ("allow", "permissions", None, "device", "fixed: the user"),
        ("allow", "no such thing", None, "device", "no rule 'no such thing'"),
        ("allow", "purge moved copies", None, "device", "no rule 'purge moved copies'"),
        ("allow", "staff rotate", "no such case", "device-over-manager", "no case 'no such case'.*: scoped staffer$"),
        ("allow", "trash add", "moved copies", "device-over-manager", "trash add has no cases"),
        ("reset", "session stop", None, None, "default rule already"),
    ],
)
def test_what_cannot_be_changed_is_refused(home: Home, mode, command, case, who, why):
    _staff(home)
    with pytest.raises(Refused, match=why):
        ChangePermissions(mode, RuleName(command, case), who).perform()


def test_changing_the_rules_is_the_users_alone(home: Home):
    c, _ = _staff(home)
    home.acting(Caller("device", A, "dev", 1))
    with pytest.raises(Refused, match="permissions is for the user"):
        ChangePermissions("allow", RuleName("session stop"), "device-over-managed").perform()


def test_the_rules_follow_the_overrides(home: Home):
    c, w = _staff(home)
    rules = perm.matrix()
    stop = RuleName("session stop")
    assert Relation.MANAGER in rules[stop].effective(stop)
    ChangePermissions("deny", RuleName("session stop"), "manager").perform()
    ChangePermissions("allow", RuleName("session stop"), "device-over-managed").perform()
    assert rules[stop].effective(stop) == {
        Relation.USER,
        Relation.D_MANAGER,
        Relation.D_UNMANAGED,
        Relation.D_MANAGED,
    }
    c = home.acting(Caller("folder", B, "mgr", 1, folder=w))
    with pytest.raises(Refused, match="relation to it is manager; session stop needs one of"):
        perm.require_on_session("session stop", c.subject, Session(C), rules[stop].effective(stop))
    c = home.acting(Caller("device", A, "dev", 1))
    perm.require_on_session("session stop", c.subject, Session(C), rules[stop].effective(stop))


def test_a_device_scope_takes_over_trust_changes_the_user_delegates(home: Home):
    c, _ = _staff(home)
    ChangeMachine(add=True, host="far", home=Path("/home/far"), machine_id="abc").perform()
    ChangePermissions("allow", RuleName("staff scope"), "device-over-manager").perform()
    ChangePermissions("allow", RuleName("staff scope"), "device-over-managed").perform()
    ChangePermissions("allow", RuleName("staff scope"), "device-over-unmanaged").perform()
    ChangePermissions("allow", RuleName("staff autostart"), "device-over-manager").perform()
    ChangePermissions("allow", RuleName("tags"), "device").perform()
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
    with pytest.raises(Refused, match=r"trash purge \(moved copies\) is for the user"):
        Purge(trash_ops.Choice(moved=True)).authorize()
    with pytest.raises(Refused, match="trash purge is for the user"):
        Purge(trash_ops.Choice(older_than_days=1)).authorize()
    home.acting(HUMAN)
    ChangePermissions("allow", RuleName("trash purge", Case.MOVED_COPIES), "device").perform()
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
    ChangePermissions("allow", RuleName("trash restore", Case.OWN_FOLDER), "manager").perform()
    assert _section(home) == {
        "trash purge": {"cases": {"moved copies": {"allow": ["device"]}}},
        "trash restore": {"cases": {"own folder": {"allow": ["manager"]}}},
    }
    home.acting(Caller("folder", B, "mgr", 1, folder=w))
    assert Restore(D[:8]).perform().lines


E = "eeeeeeee-5555-4555-8555-555555555555"


def test_purging_only_rotated_sessions_can_be_delegated_and_a_purge_of_anything_else_stays_the_users(home: Home):
    """`trash purge (rotated sessions)` covers a purge whose every entry a rotation trashed: by --rotated, or
    named. A purge that takes anything else besides follows `trash purge`; one given --moved and --rotated together
    is a purge of moved copies, the case declared first."""
    c, w = _staff(home)
    for sid, kwargs in [(D, {"reason": f"rotated to {C}", "rotated_to": C}), (E, {})]:
        portable.trash_into(c.fs.root, sid, [("transcript", home.transcript(sid, w))], **kwargs)
    rotated, plain = (next(e.name for e, mf in trash_ops.entries(c.fs) if mf and mf.session_id == s) for s in (D, E))
    home.acting(Caller("device", A, "dev", 1))

    def asked(choice: trash_ops.Choice) -> None:
        Purge(choice).perform(lambda plan: False)

    with pytest.raises(Refused, match=r"trash purge \(rotated sessions\) is for the user"):
        asked(trash_ops.Choice(rotated=True))
    home.acting(HUMAN)
    ChangePermissions("allow", RuleName("trash purge", Case.ROTATED_SESSIONS), "device").perform()
    home.acting(Caller("device", A, "dev", 1))
    asked(trash_ops.Choice(rotated=True))
    asked(trash_ops.Choice((rotated,)))
    for mixed in (trash_ops.Choice((rotated, plain)), trash_ops.Choice((plain,)), trash_ops.Choice(older_than_days=1)):
        with pytest.raises(Refused, match=r"trash purge is for the user"):
            asked(mixed)
    with pytest.raises(Refused, match=r"trash purge \(moved copies\) is for the user"):
        asked(trash_ops.Choice(moved=True, rotated=True))
    assert Purge(trash_ops.Choice(rotated=True)).perform().lines
    assert [mf.session_id for _, mf in trash_ops.entries(c.fs) if mf] == [E]


def test_check_reports_entries_it_cannot_apply():
    problems = perm.permission_problems(
        {
            RuleName("session stop"): Permission(allow=["user-x"], deny=["user"]),
            RuleName("nope"): Permission(allow=["device"]),
            RuleName("staff rotate", "nope"): Permission(allow=["device-over-manager"]),
            RuleName("session send"): Permission(allow=["manager"]),
        }
    )
    assert any("stop: user-x cannot be allowed" in p for p in problems)
    assert any("never denied anything" in p for p in problems)
    assert any("no rule 'nope'" in p for p in problems) and any(
        "staff rotate has no case 'nope'" in p for p in problems
    )
    assert any("send: manager cannot be allowed it; it can be given nothing" in p for p in problems)


def test_a_case_is_written_under_its_commands_cases_and_every_rule_under_what_it_covers(home: Home):
    """A case of a command with a rule of its own is kept under the command's `cases`, by the case's name, beside
    the command's own departures; the comments say what the section means, what each rule covers and its default,
    and are written again with every change, whatever is put in their place."""
    _staff(home)
    rotate, scoped = RuleName("staff rotate"), RuleName("staff rotate", Case.SCOPED_STAFFER)
    ChangePermissions("allow", rotate, "device-over-managed").perform()
    ChangePermissions("allow", scoped, "device-over-manager").perform()
    assert _section(home) == {
        "staff rotate": {
            "allow": ["device-over-managed"],
            "cases": {"scoped staffer": {"allow": ["device-over-manager"]}},
        }
    }
    assert Context.current().trust.permissions == {
        rotate: Permission(allow=["device-over-managed"]),
        scoped: Permission(allow=["device-over-manager"]),
    }
    file = home.config / "trust.yaml"
    text = file.read_text()
    assert "  # By default: device-over-unmanaged, manager, user.\n  staff rotate:\n" in text
    assert "    cases:\n      # A staffer with a scope. By default: user.\n      scoped staffer:\n" in text
    note = text[: text.index("\npermissions:")]
    for relation in Relation.named():
        if relation is not Relation.USER:
            assert f"#   {relation.slug} " in note and relation.meaning in note
    assert "`allow` lists who may" in note and "`deny` who may not" in note and "`cases`" in note

    file.write_text(text.replace("# By default", "# Written by hand"))
    ChangePermissions("reset", rotate, "device-over-managed").perform()
    assert "Written by hand" not in file.read_text()
    assert _section(home) == {"staff rotate": {"cases": {"scoped staffer": {"allow": ["device-over-manager"]}}}}
    ChangePermissions("reset", scoped).perform()
    assert _section(home) == {} and "`allow` lists who may" not in file.read_text()


def test_every_rule_can_be_said_above_its_entry():
    for name in perm.matrix():
        assert "By default: " in perm.described(str(name))
    assert perm.described("no such rule") is None and perm.described(A) is None


def test_the_list_puts_a_case_under_its_command_with_what_it_covers(home: Home):
    _staff(home)
    shown = run(app, ["permissions", "list"]).output.splitlines()
    cases = perm.cases()
    for name, case in cases.items():
        (row,) = [i for i, line in enumerate(shown) if line.startswith(f"  {case.case}  {case.about}")]
        above = next(line for line in reversed(shown[:row]) if not line.startswith("  "))
        assert above.startswith(case.command), name
    actions = json.loads(run(app, ["permissions", "list", "--json"]).output)["actions"]
    assert {name: (a["command"], a["case"], a["about"]) for name, a in actions.items() if "case" in a} == {
        str(name): (case.command, case.case, case.about) for name, case in cases.items()
    }


def test_a_case_is_given_with_its_command_and_picked_at_a_terminal_where_the_command_has_cases(home: Home):
    _staff(home)
    r = run(app, ["permissions", "allow", "trash purge", "device", "--case", "rotated sessions", "-y"])
    assert r.exit_code == 0, r.output
    assert _section(home) == {"trash purge": {"cases": {"rotated sessions": {"allow": ["device"]}}}}
    r = run(app, ["permissions", "allow", "trash purge", "device", "--case", "rotated"])
    assert r.exit_code == 1 and "its cases are: moved copies, rotated sessions" in r.output
    home.prompter.terminal = True
    home.prompter.answer(False, "trash purge (moved copies)", True)  # no to the migration offered first
    r = run(app, ["permissions", "allow", "trash purge", "device"])
    assert r.exit_code == 0, r.output
    asked = home.prompter.asked[1]
    # The command's own rule is the user's alone, which nothing changes, so only its cases are offered.
    assert [value for value, _ in asked.choices] == ["trash purge (moved copies)", "trash purge (rotated sessions)"]
    assert _section(home)["trash purge"]["cases"]["moved copies"] == {"allow": ["device"]}


def test_the_table_edits_permissions_as_allow_deny_and_reset_would_once_it_is_applied(home: Home):
    """`permissions edit` asks through one table of every rule; each switch changed is the change `permissions
    allow`, `deny` or `reset` makes, shown and confirmed before anything is written, several to one rule among
    them."""
    home.acting(HUMAN)
    ChangePermissions("deny", RuleName("session stop"), "manager").perform()
    home.prompter.terminal = True
    wanted = {
        ("session stop", "manager"): True,  # back to its default
        ("staff rotate", "device-over-managed"): True,
        ("staff rotate", "manager"): False,
        ("staff rotate (scoped staffer)", "device-over-manager"): True,
        ("trash purge (moved copies)", "kind:device"): True,
    }
    home.prompter.answer(wanted, True)
    r = run(app, ["permissions", "edit"])
    assert r.exit_code == 0, r.output
    asked = home.prompter.asked[0]
    rows = {row.key: row for row in asked.rows}
    assert list(rows) == [str(name) for name in perm.matrix()]  # every rule, a case after its command
    assert [c.key for c in asked.switch_columns][:2] == ["user", "manager"] and "kind:device" in rows["tags"].switches
    stop, purge = rows["session stop"].switches, rows["trash purge"].switches
    assert (stop["manager"].on, stop["manager"].default, stop["manager"].fixed) == (False, True, False)
    assert stop["user"].fixed and stop["login-over-autostart"].fixed  # never taken away, and never given
    assert purge["user"].fixed and purge["kind:device"].fixed
    assert all(rows[str(n)].label.plain.strip() == n.case for n in perm.matrix() if n.case)  # said in the line
    anyone = rows["audit --fix"].switches  # a rule anyone may take: allowed in every column, and fixed
    assert anyone.keys() == {c.key for c in asked.switch_columns}
    assert all(s.on and s.default and s.fixed for s in anyone.values())
    assert not rows["trash purge (moved copies)"].switches["kind:device"].fixed
    for said in (
        "trust.yaml: manager on session stop back to the default",
        "trust.yaml: staff rotate: deny manager, unlike the default",
        "changed   allow device on trash purge (moved copies)",
    ):
        assert said in r.output, said
    assert home.prompter.asked[1].message.startswith(
        "Go ahead with reset manager on session stop, allow device-over-managed on staff rotate"
    )
    assert _section(home) == {
        "staff rotate": {
            "allow": ["device-over-managed"],
            "deny": ["manager"],
            "cases": {"scoped staffer": {"allow": ["device-over-manager"]}},
        },
        "trash purge": {"cases": {"moved copies": {"allow": ["device"]}}},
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
