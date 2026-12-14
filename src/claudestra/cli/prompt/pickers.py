"""The lists a person picks from: one row, or several ticked, in a table that filters as one types.

Each is a Textual app run inline, under the lines the command has printed, and taken away once answered, with a
line left saying what was chosen. Typing filters the rows to those holding what is typed, in any case; the arrows
and page keys move, or the mouse; Enter answers, and Escape or ctrl-c leaves the question unanswered. Where several
are ticked, Space or a click ticks the row and Enter goes on.

The rows are the cells the lists show (`listing`), laid out here in columns as wide as their widest cell, under
their headers.
"""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.widgets import OptionList, Static

from .. import ui
from ..ui import Cell
from . import Choice, Row

SHOWN = 12  # how many rows show at once; the rest scroll


def _text(cell: Cell) -> Text:
    return cell.copy() if isinstance(cell, Text) else Text(cell)


def laid_out(headers: tuple[str, ...], rows: list[Row]) -> tuple[Text, list[Text]]:
    """The rows as lines of a table, and its header line: columns two spaces apart, each as wide as its widest
    cell, coloured as the lists colour them. The last column is not padded."""
    cells = [[_text(cell) for cell in row] for row in rows]
    count = max([len(headers), *(len(row) for row in cells)])
    widths = [
        max([len(headers[i]) if i < len(headers) else 0, *(row[i].cell_len for row in cells if i < len(row))])
        for i in range(count)
    ]
    lines = []
    for row in cells:
        for i, cell in enumerate(row[:-1]):
            cell.truncate(widths[i], pad=True)
        lines.append(Text("  ").join(row))
    header = "  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=False)).rstrip()
    return Text(header, style="bold"), lines


class Picker(App[list[str] | None]):
    """A table of choices under the question and what has been typed to filter them. It returns the values
    chosen, or None. No widget holds the keys: every key comes to the app, so a letter always filters and a key
    with a meaning here always has it, wherever the mouse was last."""

    CSS = """
    Screen { height: auto; }
    Screen:inline { border: none; }
    #ask, #header, #hint { height: 1; }
    #hint { color: $text-muted; }
    #rows { border: none; padding: 0; background: transparent; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "move('cursor_up')", priority=True),
        Binding("down", "move('cursor_down')", priority=True),
        Binding("pageup", "move('page_up')", priority=True),
        Binding("pagedown", "move('page_down')", priority=True),
        Binding("enter", "answer", priority=True),
        Binding("escape", "cancel", priority=True),
        Binding("ctrl+c", "cancel", priority=True),
    ]

    indent = 0  # how far a row's text is from the left edge, which its header keeps to
    hint = "type to filter, enter chooses, esc cancels"

    def __init__(self, message: str, choices: list[Choice], columns: tuple[str, ...] = (), current: str | None = None):
        super().__init__()
        self.message, self.columns, self.current = message, columns, current
        self.header, lines = laid_out(columns, [row for _, row in choices])
        self.values = [value for value, _ in choices]
        self.lines = dict(zip(self.values, lines, strict=True))
        self.typed = ""  # the filter
        self.shown: list[str] = []  # the values of the rows that pass the filter, as listed

    def compose(self) -> ComposeResult:
        yield Static(id="ask")
        if self.columns:
            yield Static(Text(" " * self.indent) + self.header, id="header")
        rows = OptionList(id="rows")
        rows.can_focus = False
        rows.styles.max_height = SHOWN
        yield rows
        yield Static(Text(f"({self.hint})"), id="hint")

    def on_mount(self) -> None:
        self.show()
        if self.current in self.shown:
            self.query_one("#rows", OptionList).highlighted = self.shown.index(self.current)

    def row(self, value: str) -> Text:
        """A choice as its row of the list shows it."""
        return self.lines[value]

    def show(self) -> None:
        """Show the question with what is typed, and the rows that hold it, the pointer on the first."""
        self.query_one("#ask", Static).update(Text.assemble((self.message, "bold"), " ", self.typed, (" ", "reverse")))
        rows = self.query_one("#rows", OptionList)
        self.shown = [v for v in self.values if self.typed.lower() in self.lines[v].plain.lower()]
        rows.clear_options()
        rows.add_options([self.row(v) for v in self.shown])
        rows.highlighted = 0 if self.shown else None

    @property
    def pointed(self) -> str | None:
        """The value the pointer is on."""
        at = self.query_one("#rows", OptionList).highlighted
        return None if at is None else self.shown[at]

    def on_key(self, event: events.Key) -> None:
        """A key with no meaning of its own here: a character adds to the filter, and backspace takes one off."""
        if event.key == "backspace":
            self.typed = self.typed[:-1]
        elif event.is_printable and event.character:
            self.typed += event.character
        else:
            return
        event.stop()
        self.show()

    def on_paste(self, event: events.Paste) -> None:
        self.typed += event.text.strip()
        self.show()

    def action_move(self, how: str) -> None:
        getattr(self.query_one("#rows", OptionList), f"action_{how}")()

    def action_cancel(self) -> None:
        self.exit(None)

    def action_answer(self) -> None:
        if self.pointed is not None:
            self.exit([self.pointed])

    @on(OptionList.OptionSelected, "#rows")
    def clicked(self, event: OptionList.OptionSelected) -> None:
        self.choose(event.option_index)

    def choose(self, at: int) -> None:
        """A row was clicked."""
        self.exit([self.shown[at]])


class Ticker(Picker):
    """The same table with a box to tick on every row; Enter answers with every row ticked, filtered out or not."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("space", "tick", priority=True)]

    indent = 2
    hint = "type to filter, space ticks, enter goes on, esc cancels"

    def __init__(self, message: str, choices: list[Choice], columns: tuple[str, ...], checked: frozenset[str]):
        super().__init__(message, choices, columns)
        self.ticked = set(checked)

    def row(self, value: str) -> Text:
        return Text("◉ " if value in self.ticked else "○ ") + self.lines[value]

    def choose(self, at: int) -> None:
        self.ticked ^= {self.shown[at]}
        self.query_one("#rows", OptionList).replace_option_prompt_at_index(at, self.row(self.shown[at]))

    def action_tick(self) -> None:
        at = self.query_one("#rows", OptionList).highlighted
        if at is not None:
            self.choose(at)

    def action_answer(self) -> None:
        self.exit([v for v in self.values if v in self.ticked])


def _asked(picker: Picker) -> list[str] | None:
    """Run a picker under the cursor, and leave in its place a line with what was answered."""
    answer = picker.run(inline=True)
    if answer is not None:
        chosen = picker.lines[answer[0]] if len(answer) == 1 else Text(f"{len(answer)} chosen")
        ui.out.print(Text(picker.message + " ", style="bold") + chosen)
    return answer


def one(message: str, choices: list[Choice], columns: tuple[str, ...], current: str | None) -> str | None:
    answer = _asked(Picker(message, choices, columns, current))
    return answer[0] if answer else None


def many(message: str, choices: list[Choice], columns: tuple[str, ...], checked: frozenset[str]) -> list[str] | None:
    return _asked(Ticker(message, choices, columns, checked))
