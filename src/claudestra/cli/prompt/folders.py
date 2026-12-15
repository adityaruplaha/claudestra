"""The folder a person picks: a path typed, with the folders it could go on to listed under it.

A Textual app run inline, as the lists are (`pickers.py`). What is typed is the path, and it may name a folder that
does not exist. The list under it holds the folders in the last folder the path names whose names begin with
what follows it, in any case, those beginning with a dot only once a dot is typed. The arrows move through the
list; Tab or a click takes the folder pointed at into the path, as a shell completes one, and the list goes on
into it. Enter answers with the path as typed, and Escape or ctrl-c leaves the question unanswered.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.widgets import DirectoryTree, Input, Static

from .. import ui

SHOWN = 12  # how many folders show at once; the rest scroll


def split(typed: str) -> tuple[Path, str]:
    """The folder a typed path lists, and the beginning of a name in it: what is before its last `/`, with `~` for
    the home folder, and what is after."""
    head, _, begun = typed.rpartition(os.sep)
    return Path(head or (os.sep if typed.startswith(os.sep) else ".")).expanduser(), begun


def is_folder(path: Path) -> bool:
    """Whether a path is a folder, one that cannot be asked counting as none."""
    try:
        return path.is_dir()
    except OSError:
        return False


class Folders(DirectoryTree):
    """The folders of one folder whose names begin with what was typed."""

    begun = ""

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        begun = self.begun.lower()
        shown = [p for p in paths if p.name.lower().startswith(begun) and (begun or not p.name.startswith("."))]
        return [p for p in shown if is_folder(p)]


class FolderPicker(App[str | None]):
    """The path under the question, and the folders it could go on to. It returns the path as typed, or None."""

    # A tree takes what is left of its screen unless sized to its lines, and an inline screen leaves it one line;
    # `auto`, under its `max_height`, shows as many folders as are listed, up to `SHOWN`.
    CSS = """
    Screen { height: auto; }
    Screen:inline { border: none; }
    #ask, #hint { height: 1; }
    #hint { color: $text-muted; }
    #path { border: none; height: 1; padding: 0; background: transparent; }
    #folders { background: transparent; height: auto; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "move('cursor_up')", priority=True),
        Binding("down", "move('cursor_down')", priority=True),
        Binding("pageup", "move('page_up')", priority=True),
        Binding("pagedown", "move('page_down')", priority=True),
        Binding("tab", "complete", priority=True),
        Binding("enter", "answer", priority=True),
        Binding("escape", "cancel", priority=True),
        Binding("ctrl+c", "cancel", priority=True),
    ]

    def __init__(self, message: str, start: Path):
        super().__init__()
        self.message = message
        self.start = f"{str(start).rstrip(os.sep)}{os.sep}"  # inside the folder it starts in

    def compose(self) -> ComposeResult:
        yield Static(Text(self.message, style="bold"), id="ask")
        yield Input(self.start, id="path")
        folder, begun = split(self.start)
        folders = Folders(folder, id="folders")
        folders.begun, folders.show_root, folders.can_focus = begun, False, False
        folders.styles.max_height = SHOWN
        yield folders
        yield Static(Text("(type a path, tab or a click completes it, enter chooses, esc cancels)"), id="hint")

    def on_mount(self) -> None:
        typed = self.query_one(Input)
        typed.focus()
        typed.cursor_position = len(typed.value)

    @on(Input.Changed, "#path")
    def list_what_is_typed(self, event: Input.Changed) -> None:
        """List the folders the path could go on to."""
        folders = self.query_one(Folders)
        folder, begun = split(event.value)
        if not folder.is_dir():
            folder, begun = folders.path, "\0"  # a folder that is not there holds none: nothing is listed
        if (Path(folders.path), folders.begun) != (folder, begun):
            folders.begun = begun
            folders.path = folder  # which lists it again

    def take(self, folder: Path) -> None:
        """Put a folder into the path, to go on from inside it."""
        typed = self.query_one(Input)
        typed.value = f"{str(folder).rstrip(os.sep)}{os.sep}"
        typed.cursor_position = len(typed.value)

    def action_move(self, how: str) -> None:
        getattr(self.query_one(Folders), f"action_{how}")()

    def action_complete(self) -> None:
        """Take the folder pointed at, or the first listed where the pointer is on none."""
        folders = self.query_one(Folders)
        node = folders.cursor_node
        if node is None or node is folders.root:
            node = next(iter(folders.root.children), None)
        if node is not None and node.data is not None:
            self.take(node.data.path)

    @on(DirectoryTree.DirectorySelected)
    def clicked(self, event: DirectoryTree.DirectorySelected) -> None:
        self.take(event.path)

    def action_answer(self) -> None:
        typed = self.query_one(Input).value
        self.exit(typed.rstrip(os.sep) or typed)

    def action_cancel(self) -> None:
        self.exit(None)


def folder(message: str, start: Path) -> str | None:
    """Ask for a folder under the cursor, and leave in its place a line with the path given."""
    answer = FolderPicker(message, start).run(inline=True)
    if answer is not None:
        ui.out.print(Text(message + " ", style="bold") + Text(answer))
    return answer
