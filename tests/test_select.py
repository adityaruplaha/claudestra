"""The selectors: a value given is used as given; at a terminal one is picked from a list narrowed by what the
command allows; off a terminal the command refuses and names what to give; and shell completion offers the
same values the picker would."""

from __future__ import annotations

import pytest
import typer

from claudestra.cli import select
from claudestra.errors import NoMatch, Refused

from conftest import HERE, HUMAN, A, B, C, Home, Scripted


def test_off_a_terminal_it_names_what_to_give(home: Home, capsys):
    home.acting(HUMAN)
    for chooser, what in (
        (select.Sessions(), "a session"),
        (select.Staffers(), "a staffer"),
        (select.TrashEntries(), "a trash entry"),
        (select.Folder(), "the folder"),
        (select.OneOf({"a": ""}, "a scope", "?"), "a scope"),
        (select.Sessions(many=True), "a session"),
    ):
        with pytest.raises(typer.Exit):
            chooser.get(None)
        assert f"give {what}" in capsys.readouterr().err


def test_a_value_given_is_used_and_a_bad_choice_refused(home: Home):
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.acting(HUMAN)
    assert select.Sessions().get(A).id == A
    assert [s.id for s in select.Sessions(many=True).get([A])] == [A]
    assert select.Staffers().get("one").id == A
    assert select.OneOf({"device": "", "folder": ""}, "a scope", "?").get("folder") == "folder"
    with pytest.raises(Refused, match="a scope is one of device, not 'nope'"):
        select.OneOf({"device": ""}, "a scope", "?").get("nope")


def test_the_list_is_narrowed_and_completion_agrees(home: Home, at_terminal: Scripted):
    for sid in (A, B, C):
        home.transcript(sid, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.staff_file(B, "two", {"elsewhere": "~/w"})
    home.acting(HUMAN, {A: "folder"})
    at_terminal.every("select", lambda asked: asked.values[0])
    off_staff = select.Sessions(staff=False, message="off staff")
    off_staff.get()
    select.Staffers(here=True, message="here").get()
    select.Staffers().where(on="elsewhere", message="there").get()
    select.Staffers(scoped=True, message="scoped").get()
    offered = {asked.message: asked.values for asked in at_terminal.asked}
    assert offered["off staff"] == [C] == [v for v, _ in off_staff.complete("")]
    assert offered["here"] == [A]
    assert offered["there"] == [B]
    assert offered["scoped"] == [A]
    assert [v for v, _ in select.Staffers(scoped=True).complete("")] == ["one"]  # completed by name


def test_several_are_ticked_from_one_list(home: Home, at_terminal: Scripted):
    for sid in (A, B):
        home.transcript(sid, home.folder("w"))
    home.acting(HUMAN)
    at_terminal.answer(lambda asked: asked.values)
    assert sorted(s.id for s in select.Sessions(many=True).get(None)) == [A, B]
    at_terminal.answer([])  # ticking none is no answer, unless the selector says it is one
    with pytest.raises(typer.Exit):
        select.Sessions(many=True).get(None)
    at_terminal.answer([])
    assert select.Sessions(many=True).where(none=True).get(None) == []


def test_a_picker_is_given_the_rows_the_lists_show(home: Home, at_terminal: Scripted):
    """A picker gets its columns' headers and, for each choice, the cells the matching list shows, coloured as
    there."""
    home.transcript(A, home.folder("w"))
    home.staff_file(A, "one", {HERE: "~/w"})
    home.staff_file(B, "a-longer-name", {"elsewhere": "~/w"})
    home.acting(HUMAN, {A: "device"})
    at_terminal.answer(lambda asked: asked.values[0])
    select.Staffers().get()
    [asked] = at_terminal.asked
    assert asked.columns == ("name", "session", "scope", "lives on")
    rows = dict(asked.choices)
    assert [cell.plain for cell in rows[A]][:3] == ["one", A[:8], "device"]
    assert "elsewhere" in rows[B][3].plain
    assert rows[A][1].style == "cyan" and "magenta" in rows[A][2].style and rows[A][0].style == "bold"


def test_a_staffer_that_lives_elsewhere_is_named_by_its_id_prefix(home: Home):
    home.staff_file(B, "far", {"elsewhere": "~/w"})
    home.acting(HUMAN)
    assert select.Staffers().get(B[:8]).id == B
    with pytest.raises(NoMatch):
        select.Staffers().get(B[:7])  # shorter than a prefix may be
