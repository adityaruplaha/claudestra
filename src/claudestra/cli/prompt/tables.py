"""The table a person edits: rows and columns of switches, each on or off, changed in place and applied together.

A Textual app run inline, as the lists are (`pickers.py`). The arrows move from cell to cell, or the mouse; Space
or a click changes the cell; Enter answers with every cell changed, and Escape or ctrl-c leaves the table as it
was. A cell shows whether it is on, and whether that is its default: `yes` or `-` at the default, `yes*` or `no*`
away from it, as the lists that show the same switches mark them. One changed since the table opened is marked
`▸`. A cell that cannot be changed is dimmed, an off one shown as `·`, and changing it rings the bell and says so
under the table; where a row has no switch in a column the cell is empty. A line under the table says what each
mark means, and another what the cell under the cursor is.
"""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.coordinate import Coordinate
from textual.message import Message
from textual.widgets import DataTable, Static

from .. import ui
from . import Switch, SwitchColumn, Switched, SwitchRow

SHOWN = 20  # how many lines of the table show at once; the rest scroll
CHANGED = "▸"
# What the marks in the cells mean, under the table.
LEGEND = Text.assemble(
    ("yes", "green"),
    " allowed   - not allowed   * not the default   ",
    (CHANGED, "bold"),
    " changed here   dimmed ",
    ("yes", "dim"),
    " or ",
    ("·", "dim"),
    " cannot change   blank: does not apply",
)


def cell(switch: Switch | None, on: bool) -> Text:
    """A switch as its cell shows it, `on` being how it stands in the table."""
    if switch is None:
        return Text("")
    away = "*" if on != switch.default else ""
    said = f"yes{away}" if on else (f"no{away}" if switch.default else "-")
    style = "green" if on else ("red" if switch.default else "")
    if switch.fixed:
        said, style = (said if on else "·"), "dim"
    if on != switch.on:
        return Text(f"{CHANGED}{said}", style=f"bold {style}".strip())
    return Text(f" {said}", style=style)


class Cells(DataTable):
    """The table, which also says which cell a click was on."""

    class Clicked(Message):
        def __init__(self, coordinate: Coordinate) -> None:
            super().__init__()
            self.coordinate = coordinate

    def on_click(self, event: events.Click) -> None:
        meta = event.style.meta
        if meta.get("row", -1) >= 0 and meta.get("column", -1) >= 0 and not meta.get("out_of_bounds", False):
            self.post_message(self.Clicked(Coordinate(meta["row"], meta["column"])))


class Switches(App[Switched | None]):
    """The table under its question, with a line saying what the marks mean and one about the cell the cursor is
    on. It returns each cell changed, with whether it is on, or None."""

    # The table is as wide as its columns, and its header and row labels are on the terminal's own background
    # rather than a panel's, so it reads as one plain table.
    CSS = """
    Screen { height: auto; }
    Screen:inline { border: none; }
    #ask, #legend, #about, #hint { height: 1; }
    #legend, #hint { color: $text-muted; }
    #table { background: transparent; width: auto; }
    #table > .datatable--header, #table:focus > .datatable--header { background: transparent; background-tint: 0%; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("space", "switch", priority=True),
        Binding("enter", "answer", priority=True),
        Binding("escape", "cancel", priority=True),
        Binding("ctrl+c", "cancel", priority=True),
    ]

    def __init__(self, message: str, columns: list[SwitchColumn], rows: list[SwitchRow]):
        super().__init__()
        self.message, self.columns, self.rows = message, columns, rows
        self.switches = {(row.key, column): switch for row in rows for column, switch in row.switches.items()}
        self.on = {at: switch.on for at, switch in self.switches.items()}  # each switch as it stands in the table

    @property
    def changed(self) -> Switched:
        return {at: on for at, on in self.on.items() if on != self.switches[at].on}

    def compose(self) -> ComposeResult:
        yield Static(Text(self.message, style="bold"), id="ask")
        lines = max(column.header.count("\n") for column in self.columns) + 1
        table = Cells(id="table", cursor_type="cell", header_height=lines)
        table.styles.max_height = SHOWN
        yield table
        yield Static(LEGEND, id="legend")
        yield Static(id="about")
        yield Static(id="hint")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        for column in self.columns:
            table.add_column(Text(column.header, justify="center"), key=column.key)
        for row in self.rows:
            cells = [cell(row.switches.get(c.key), self.on.get((row.key, c.key), False)) for c in self.columns]
            table.add_row(*cells, key=row.key, label=row.label)
        table.focus()
        self.say()

    def at(self, coordinate: Coordinate) -> tuple[str, str]:
        """The row and the column of a cell, by their keys."""
        row, column = self.query_one(DataTable).coordinate_to_cell_key(coordinate)
        return str(row.value), str(column.value)

    def say(self, refused: str = "") -> None:
        """Say what the cell under the cursor is, or why it was not changed, and how many cells are."""
        table = self.query_one(DataTable)
        row_key, column_key = at = self.at(table.cursor_coordinate)
        row = next(r for r in self.rows if r.key == row_key)
        column = next(c for c in self.columns if c.key == column_key)
        switch = self.switches.get(at)
        if switch is None:
            state = "nothing to change here"
        else:
            on = self.on[at]
            state = "allowed" if on else "not allowed"
            state += ", the default" if on == switch.default else ", unlike the default"
            state += "; cannot be changed" if switch.fixed else ""
        about = Text.assemble((row.about, "bold"), f", {column.about}: ", refused or state)
        self.query_one("#about", Static).update(about)
        count = len(self.changed)
        enter = (
            f"enter saves {count} change{'' if count == 1 else 's'}" if count else "enter leaves the rules as they are"
        )
        self.query_one("#hint", Static).update(Text(f"(arrows move, space or a click changes, {enter}, esc cancels)"))

    def switch(self, coordinate: Coordinate) -> None:
        """Change the cell at `coordinate`, where it holds a switch that may change."""
        at = self.at(coordinate)
        switch = self.switches.get(at)
        if switch is None or switch.fixed:
            self.bell()
            self.say("cannot be changed" if switch else "nothing to change here")
            return
        self.on[at] = not self.on[at]
        self.query_one(DataTable).update_cell_at(coordinate, cell(switch, self.on[at]))
        self.say()

    def action_switch(self) -> None:
        self.switch(self.query_one(DataTable).cursor_coordinate)

    @on(Cells.Clicked)
    def clicked(self, event: Cells.Clicked) -> None:
        """A click on a cell changes it; the table has moved the cursor there."""
        self.switch(event.coordinate)

    @on(DataTable.CellHighlighted)
    def moved(self) -> None:
        self.say()

    def action_answer(self) -> None:
        self.exit(self.changed)

    def action_cancel(self) -> None:
        self.exit(None)


def edited(message: str, columns: list[SwitchColumn], rows: list[SwitchRow]) -> Switched | None:
    """Show the table under the cursor, and leave in its place a line with how much was changed."""
    answer = Switches(message, columns, rows).run(inline=True)
    if answer is not None:
        ui.out.print(Text(message + " ", style="bold") + Text(f"{len(answer)} changed"))
    return answer
