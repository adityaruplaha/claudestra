"""The questions a person is asked at a terminal: the lists, driven as Textual's own harness drives an app (keys and
the mouse, with no terminal), and the yes/no and typed-text questions, fed their answers on standard input."""

from __future__ import annotations

import asyncio
import io
from collections.abc import Awaitable, Callable

import pytest
from rich.text import Text
from textual.pilot import Pilot
from textual.widgets import OptionList, Static

from claudestra.cli import prompt
from claudestra.cli.prompt import pickers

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
    typed("\n")
    assert terminal.path("Which folder?", tmp_path) == str(tmp_path)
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
