"""The questions a person is asked at a terminal: the lists, the table of switches and the folder, driven as
Textual's own harness drives an app (keys and the mouse, with no terminal), and the yes/no and typed-text questions,
fed their answers on standard input."""

from __future__ import annotations

import asyncio
import io
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
import typer
from rich.text import Text
from textual.coordinate import Coordinate
from textual.pilot import Pilot
from textual.widgets import DataTable, Input, OptionList, Static

from claudestra.cli import prompt
from claudestra.cli.prompt import folders, pickers, tables

from conftest import Home

CHOICES = [
    ("a", (Text("one", style="bold"), Text("aaaaaaaa", style="cyan"), "device")),
    ("b", (Text("a-longer-name", style="bold"), Text("bbbbbbbb", style="cyan"), "-")),
    ("c", (Text("three", style="bold"), Text("cccccccc", style="cyan"), "folder")),
]
COLUMNS = ("name", "session", "scope")


def answered(picker: pickers.Picker, drive: Callable[[Pilot], Awaitable[None]]) -> list[str] | None:
    """What a picker answers once `drive` has pressed its keys."""

    async def run() -> list[str] | None:
        async with picker.run_test() as pilot:
            await drive(pilot)
            await pilot.pause()
        return picker.return_value

    return asyncio.run(run())


def shown(picker: pickers.Picker) -> list[str]:
    """The rows on show, as text."""
    rows = picker.query_one("#rows", OptionList)
    return [str(rows.get_option_at_index(i).prompt) for i in range(rows.option_count)]


def test_the_rows_are_a_table_under_their_headers_coloured_as_the_lists_are():
    header, lines = pickers.laid_out(COLUMNS, [row for _, row in CHOICES])
    assert header.plain.index("session") == lines[0].plain.index("aaaaaaaa") == lines[1].plain.index("bbbbbbbb")
    assert header.plain.index("scope") == lines[0].plain.index("device") == lines[2].plain.index("folder")
    assert [line.plain for line in lines] == [line.plain.rstrip() for line in lines]  # the last column is not padded
    styles = {lines[0].plain[s.start : s.end].strip(): str(s.style) for s in lines[0].spans}
    assert styles["one"] == "bold" and styles["aaaaaaaa"] == "cyan"


def test_enter_answers_with_the_row_the_pointer_is_on():
    async def first(pilot: Pilot) -> None:
        await pilot.press("enter")

    async def third(pilot: Pilot) -> None:
        await pilot.press("down", "down", "up", "down", "enter")

    assert answered(pickers.Picker("Which?", CHOICES, COLUMNS), first) == ["a"]
    assert answered(pickers.Picker("Which?", CHOICES, COLUMNS), third) == ["c"]
    assert answered(pickers.Picker("Which?", CHOICES, COLUMNS, current="b"), first) == ["b"]  # it begins on `current`


def test_typing_filters_the_rows_in_any_case_and_the_pointer_goes_to_the_first():
    seen: dict[str, list[str]] = {}

    async def drive(pilot: Pilot) -> None:
        picker = pilot.app
        header = picker.query_one("#header", Static)
        seen["all"] = [str(header.render()), *shown(picker)]
        seen["asked"] = [str(picker.query_one("#ask", Static).render())]
        await pilot.press("down", "O", "N")  # "ON": one, a-lONger-name
        seen["on"] = shown(picker)
        await pilot.press("g")
        seen["ong"] = shown(picker)
        await pilot.press("x")
        seen["none"] = shown(picker)
        await pilot.press("enter")  # nothing to answer with, so it goes on asking
        await pilot.press("backspace", "enter")

    assert answered(pickers.Picker("Which?", CHOICES, COLUMNS), drive) == ["b"]
    assert seen["all"][0].split() == list(COLUMNS) and len(seen["all"]) == 4
    assert seen["asked"][0].startswith("Which?")
    assert [row.split()[0] for row in seen["on"]] == ["one", "a-longer-name"]
    assert [row.split()[0] for row in seen["ong"]] == ["a-longer-name"] and seen["none"] == []


@pytest.mark.parametrize("key", ["escape", "ctrl+c"])
def test_escape_or_ctrl_c_leaves_the_question_unanswered(key: str):
    async def drive(pilot: Pilot) -> None:
        await pilot.press("down", key)

    assert answered(pickers.Picker("Which?", CHOICES, COLUMNS), drive) is None
    assert answered(pickers.Ticker("Which?", CHOICES, COLUMNS, frozenset({"a"})), drive) is None


def test_a_click_answers_with_the_row_clicked():
    async def drive(pilot: Pilot) -> None:
        await pilot.press("t")  # three, alone
        await pilot.click("#rows", offset=(3, 0))

    assert answered(pickers.Picker("Which?", CHOICES, COLUMNS), drive) == ["c"]


def test_several_are_ticked_with_space_or_a_click_and_enter_goes_on():
    seen: dict[str, list[str]] = {}

    async def drive(pilot: Pilot) -> None:
        picker = pilot.app
        seen["begun"] = shown(picker)
        await pilot.press("space")  # a, ticked to begin with, is unticked
        await pilot.press("down", "down", "space")  # c
        await pilot.click("#rows", offset=(3, 1))  # b, by the mouse
        await pilot.click("#rows", offset=(3, 1))  # and back; the keys go on filtering after a click
        await pilot.press("f", "o")  # only "folder" (c) is on show; a is ticked no more, c stays ticked
        seen["filtered"] = shown(picker)
        await pilot.press("backspace", "backspace", "space")  # the pointer is on the first row again: a
        await pilot.press("enter")

    picker = pickers.Ticker("Which?", CHOICES, COLUMNS, frozenset({"a"}))
    assert answered(picker, drive) == ["a", "c"]  # in the order listed
    assert [row[0] for row in seen["begun"]] == ["◉", "○", "○"]
    assert [row[0] for row in seen["filtered"]] == ["◉"]


def test_ticking_none_is_an_answer_of_none():
    async def drive(pilot: Pilot) -> None:
        await pilot.press("enter")

    assert answered(pickers.Ticker("Which?", CHOICES, COLUMNS, frozenset()), drive) == []


# --- yes or no, and typed text ---------------------------------------------------------------------------


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """What the person types at the terminal, as standard input gives it."""
    return lambda text: monkeypatch.setattr("sys.stdin", io.StringIO(text))


def test_yes_or_no_takes_y_or_n_and_enter_for_the_default(typed, capsys):
    terminal = prompt.Terminal()
    typed("y\n")
    assert terminal.confirm("Go [ahead]?", False) is True
    assert "Go [ahead]?" in capsys.readouterr().out  # as written: a name in brackets is not markup
    typed("n\n")
    assert terminal.confirm("Go ahead?", True) is False
    typed("\n\n")
    assert terminal.confirm("Go ahead?", False) is False and terminal.confirm("Go ahead?", True) is True
    typed("")  # the terminal closed, as ctrl-d does
    assert terminal.confirm("Go ahead?", True) is None


def test_typed_text_is_as_typed_and_enter_alone_gives_the_default(typed, tmp_path):
    terminal = prompt.Terminal()
    typed("a new name\n\n\n")
    assert terminal.text("New name:", "old") == "a new name"
    assert terminal.text("New name:", "old") == "old" and terminal.text("New name:", "") == ""
    typed("")
    assert terminal.text("New name:", "old") is None


def test_a_question_left_unanswered_ends_the_command_and_a_yes_or_no_is_a_no(home: Home):
    home.prompter.terminal = True
    home.prompter.answer(None, None, None)
    with pytest.raises(prompt.Cancelled) as left:
        prompt.text("New name:", "the new name")
    assert left.value.exit_code == 130
    with pytest.raises(prompt.Cancelled):
        prompt.select("Which?", CHOICES, "a session")
    assert prompt.confirm("Go ahead?") is False


# --- a table of switches ------------------------------------------------------------------------------

SWITCH_COLUMNS = [
    prompt.SwitchColumn("user", "user", "the user"),
    prompt.SwitchColumn("manager", "manager", "a manager"),
    prompt.SwitchColumn("kind:device", "any\ndevice", "a device scope"),
]
SWITCH_ROWS = [
    prompt.SwitchRow(
        "stop",
        "stop",
        "session stop",
        {"user": prompt.Switch(True, True, fixed=True), "manager": prompt.Switch(False, True)},
    ),
    prompt.SwitchRow(
        "tags",
        "tags",
        "tags",
        {"user": prompt.Switch(True, True, fixed=True), "kind:device": prompt.Switch(False, False)},
    ),
    prompt.SwitchRow("audit", "audit --fix", "audit --fix", {}),
]


def switched(drive: Callable[[Pilot, tables.Switches], Awaitable[None]]) -> tuple[prompt.Switched | None, list]:
    """What the table answers once `drive` has pressed its keys, and its cells as they stood then, row by row."""

    async def run() -> tuple[prompt.Switched | None, list]:
        table = tables.Switches("Who may?", SWITCH_COLUMNS, SWITCH_ROWS)
        async with table.run_test(size=(100, 30)) as pilot:
            await drive(pilot, table)
            await pilot.pause()
            cells = table.query_one(DataTable)
            rows = [
                [str(cells.get_cell_at(Coordinate(r, c))).strip() for c in range(len(SWITCH_COLUMNS))]
                for r in range(len(SWITCH_ROWS))
            ]
            await pilot.press("enter")
            await pilot.pause()
        return table.return_value, rows

    return asyncio.run(run())


def said(table: tables.Switches) -> str:
    return str(table.query_one("#about", Static).render())


def test_a_table_of_switches_shows_each_as_it_stands_against_its_default_and_enter_alone_changes_none():
    async def nothing(pilot: Pilot, table: tables.Switches) -> None:
        assert said(table) == "session stop, the user: allowed, the default; cannot be changed"
        assert "enter leaves the rules as they are" in str(table.query_one("#hint", Static).render())
        legend = str(table.query_one("#legend", Static).render())
        assert all(mark in legend for mark in ("yes", "-", "*", tables.CHANGED, "·", "blank"))
        cells = table.query_one(DataTable)
        assert cells.size.width == cells.virtual_size.width < table.size.width  # as wide as its columns

    answer, rows = switched(nothing)
    assert answer == {}
    assert rows == [["yes", "no*", ""], ["yes", "", "-"], ["", "", ""]]


def test_space_changes_the_switch_under_the_cursor_and_marks_it_and_again_puts_it_back():
    async def changing(pilot: Pilot, table: tables.Switches) -> None:
        await pilot.press("right", "space")
        assert said(table) == "session stop, a manager: allowed, the default"
        await pilot.press("down", "right", "space", "space", "space")
        assert said(table) == "tags, a device scope: allowed, unlike the default"
        assert "enter saves 2 changes" in str(table.query_one("#hint", Static).render())

    answer, rows = switched(changing)
    assert answer == {("stop", "manager"): True, ("tags", "kind:device"): True}
    assert rows == [["yes", "▸yes", ""], ["yes", "", "▸yes*"], ["", "", ""]]

    async def and_back(pilot: Pilot, table: tables.Switches) -> None:
        await pilot.press("right", "space", "space")

    assert switched(and_back) == ({}, [["yes", "no*", ""], ["yes", "", "-"], ["", "", ""]])


def test_a_switch_that_cannot_change_and_a_cell_with_none_stay_as_they_are():
    async def refused(pilot: Pilot, table: tables.Switches) -> None:
        await pilot.press("space")
        assert said(table) == "session stop, the user: cannot be changed"
        await pilot.press("down", "right", "space")
        assert said(table) == "tags, a manager: nothing to change here"
        await pilot.press("down", "space")

    assert switched(refused)[0] == {}
    assert tables.cell(prompt.Switch(True, True, fixed=True), True).style == "dim"
    assert tables.cell(prompt.Switch(False, False, fixed=True), False).plain.strip() == "·"


def test_a_click_changes_the_switch_clicked():
    async def clicking(pilot: Pilot, table: tables.Switches) -> None:
        cells = table.query_one(DataTable)
        at = {
            (r, c): (x, y)
            for y in range(cells.size.height)
            for x in range(cells.size.width)
            if (meta := cells.get_style_at(x, y).meta).get("row", -1) >= 0
            and (c := meta.get("column", -1)) >= 0
            and (r := meta["row"]) >= 0
        }
        await pilot.click(DataTable, offset=at[0, 1])
        await pilot.click(DataTable, offset=at[1, 2])
        await pilot.click(DataTable, offset=at[1, 0])  # the user's, which cannot change

    assert switched(clicking)[0] == {("stop", "manager"): True, ("tags", "kind:device"): True}


@pytest.mark.parametrize("key", ["escape", "ctrl+c"])
def test_escape_leaves_a_table_of_switches_as_it_was(key: str):
    async def run() -> prompt.Switched | None:
        table = tables.Switches("Who may?", SWITCH_COLUMNS, SWITCH_ROWS)
        async with table.run_test() as pilot:
            await pilot.press("right", "space", key)
        return table.return_value

    assert asyncio.run(run()) is None


def test_a_table_of_switches_is_shown_only_at_a_terminal_and_one_left_unanswered_ends_the_command(home: Home, capsys):
    with pytest.raises(typer.Exit):
        prompt.switches("Who may?", SWITCH_COLUMNS, SWITCH_ROWS, "run `this` in its place")
    assert "only at a terminal; run `this` in its place" in capsys.readouterr().err
    home.prompter.terminal = True
    home.prompter.answer(None, {("stop", "manager"): True})
    with pytest.raises(prompt.Cancelled):
        prompt.switches("Who may?", SWITCH_COLUMNS, SWITCH_ROWS, "run `this` in its place")
    assert prompt.switches("Who may?", SWITCH_COLUMNS, SWITCH_ROWS, "run `this`") == {("stop", "manager"): True}


# --- a folder ---------------------------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    top = tmp_path / "top"
    for name in ("Documents/Tools", "Documents/notes", "Downloads", "music", ".cache"):
        (top / name).mkdir(parents=True)
    (top / "Dockerfile").write_text("")
    return top


def folder(start, drive: Callable[[Pilot, folders.FolderPicker], Awaitable[None]]) -> str | None:
    async def run() -> str | None:
        picker = folders.FolderPicker("Which folder?", start)
        async with picker.run_test() as pilot:
            await settled(pilot, picker)
            await drive(pilot, picker)
            await pilot.press("enter")
        return picker.return_value

    return asyncio.run(run())


async def settled(pilot: Pilot, picker: folders.FolderPicker) -> None:
    """Once the folders of what is typed are listed, which happens off the app's own thread."""
    await pilot.pause()
    tree = picker.query_one(folders.Folders)
    for _ in range(200):
        if tree.root.data.loaded and tree.root.data.path == Path(tree.path):
            break
        await pilot.pause(0.01)
    await pilot.pause()


def listed(picker: folders.FolderPicker) -> list[str]:
    return [str(node.label) for node in picker.query_one(folders.Folders).root.children]


def test_enter_alone_gives_the_folder_it_begins_in_and_a_path_is_given_as_typed(tree):
    async def nothing(pilot: Pilot, picker: folders.FolderPicker) -> None:
        assert listed(picker) == ["Documents", "Downloads", "music"]  # folders only, and none that is hidden

    assert folder(tree, nothing) == str(tree)

    async def typing(pilot: Pilot, picker: folders.FolderPicker) -> None:
        await pilot.press(*"new/one")

    assert folder(tree, typing) == f"{tree}/new/one"  # one that is not there yet may be given


def test_what_is_typed_narrows_the_folders_and_tab_takes_the_one_pointed_at(tree):
    async def completing(pilot: Pilot, picker: folders.FolderPicker) -> None:
        await pilot.press("d", "o")
        await settled(pilot, picker)
        assert listed(picker) == ["Documents", "Downloads"]
        await pilot.press("down", "down", "tab")  # the second of them
        await settled(pilot, picker)
        assert picker.query_one(Input).value == f"{tree}/Downloads/" and listed(picker) == []
        await pilot.press(*["backspace"] * len("ownloads/"), "o", "c", "tab")  # the first listed, with no pointer
        await settled(pilot, picker)
        assert listed(picker) == ["notes", "Tools"]
        await pilot.press("t", "tab")
        await settled(pilot, picker)

    assert folder(tree, completing) == f"{tree}/Documents/Tools"


def test_the_list_shows_each_folder_listed_up_to_its_limit(tree):
    for n in range(folders.SHOWN + 2):
        (tree / "many" / f"f{n:02}").mkdir(parents=True)

    async def shown(pilot: Pilot, picker: folders.FolderPicker) -> None:
        listing = picker.query_one(folders.Folders)
        assert listing.size.height == len(listed(picker)) < folders.SHOWN
        await pilot.press(*"many/")
        await settled(pilot, picker)
        assert listing.size.height == folders.SHOWN < len(listed(picker))

    folder(tree, shown)


def test_a_dot_typed_lists_the_hidden_folders_and_escape_leaves_the_question_unanswered(tree):
    async def hidden(pilot: Pilot, picker: folders.FolderPicker) -> None:
        await pilot.press(".")
        await settled(pilot, picker)
        assert listed(picker) == [".cache"]
        await pilot.press("escape")

    assert folder(tree, hidden) is None
    assert folders.split("~/x/Do") == (Path.home() / "x", "Do") and folders.split("/Do") == (Path("/"), "Do")
