"""What a command acts on, selected one way everywhere (docs/architecture.md §10).

A selector is declared once for a kind of argument, with what the command allows (`Sessions(staff=False,
running=False)`, `Staffers(scoped=True)`), and gives three things from those same restrictions, so they
never disagree: the command-line argument with its help and shell completion (`.arg`), the list a person
picks from at a terminal, and the value a token names (`.get`). Given on the command line, a value is used
as given; left out at a terminal, it is picked from the list; left out with no terminal, which is how a
session runs claudestra, the command refuses and names what to give. `.where(...)` narrows a selector
further with what is only known as the command runs, such as the machine a staffer must work on.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import questionary
import typer

from ..caller import Refused
from ..claude_fs import UUID
from ..ops import trash as trash_ops
from ..portable import given_folder
from . import listing, ui
from .listing import Cell
from .ui import fail, label, state_text, where

Row = tuple[Cell, ...]  # a choice as a picker shows it: its cells, in the selector's columns


def _need(what: str) -> None:
    if not ui.interactive():
        raise fail(f"give {what}; claudestra picks it from a list only at a terminal")


def _context():
    """The process's context; completion runs before any command, so it makes its own."""
    from ..context import Context

    return Context._current or Context(None, None)


class _Title(list):
    """A choice's title as prompt_toolkit tokens, which questionary's search filter can also read as text: it
    lower-cases a title to match what is typed, and a plain list has no `lower`."""

    def lower(self) -> str:
        return "".join(text for _, text in self).lower()


def _table(
    columns: tuple[str, ...], choices: list[tuple[str, Row]], hint: str, indent: int, checked: frozenset = frozenset()
) -> tuple[list[questionary.Choice], str]:
    """The choices as questionary shows them, in aligned, coloured columns, and the instruction, with the
    columns' header under it, indented past the pointer and any tick box. The header is not a row: questionary
    moves the pointer to the first row whenever one types, so a header row could be ticked or picked."""
    header, rows = listing.aligned(columns, [cells for _, cells in choices])
    items = [
        questionary.Choice(_Title(toks), value=v, checked=v in checked)
        for (v, _), toks in zip(choices, rows, strict=True)
    ]
    return items, hint + ("\n" + " " * (3 + indent) + header if columns else "")


def pick(
    message: str, choices: list[tuple[str, Row]], what: str, columns: tuple[str, ...] = (), current: str | None = None
) -> str:
    """One value from (value, row) pairs, picked at a terminal from a table that filters as one types, the pointer
    on `current` to begin with."""
    _need(what)
    if not choices:
        raise fail(f"there is no {what} to choose from")
    items, instruction = _table(columns, choices, "(type to filter)", indent=0)
    answer = questionary.select(
        message,
        choices=items,
        default=next((i for i in items if i.value == current), None),
        use_search_filter=True,
        use_jk_keys=False,
        instruction=instruction,
    ).ask()
    if answer is None:
        raise typer.Exit(130)
    return answer


def pick_many(
    message: str,
    choices: list[tuple[str, Row]],
    what: str,
    columns: tuple[str, ...] = (),
    checked: frozenset = frozenset(),
    none: bool = False,
) -> list[str]:
    """Any number of values ticked at a terminal in a table that filters as one types, those in `checked` ticked
    to begin with; at least one unless `none`, where ticking none is an answer."""
    _need(what)
    if not choices:
        raise fail(f"there is no {what} to choose from")
    items, instruction = _table(
        columns, choices, "(type to filter, space ticks, enter goes on)", indent=2, checked=checked
    )
    answer = questionary.checkbox(
        message, choices=items, use_search_filter=True, use_jk_keys=False, instruction=instruction
    ).ask()
    if answer is None or (not answer and not none):
        raise typer.Exit(130)
    return answer


class Selector:
    """One kind of argument. A subclass says what can be chosen (`choices`) and what a token names (`resolve`)."""

    what = "a value"  # what to give, as a refusal names it
    message = "Which?"
    help = ""
    columns: tuple[str, ...] = ()  # the picker's column headers, as the matching list names them
    checked: frozenset = frozenset()  # for a selector of many, what is ticked to begin with
    none: bool = False  # for a selector of many, whether ticking nothing is an answer
    current: str | None = None  # for a selector of one, the value the pointer starts on

    def __init__(self, *, many: bool = False, message: str | None = None, help: str | None = None):
        self.many = many
        self.message = message or self.message
        self.help = help or self.help

    def where(self, **narrower) -> Selector:
        """A copy narrowed further, with what is only known as the command runs."""
        other = copy.copy(self)
        for k, v in narrower.items():
            setattr(other, k, v)
        return other

    def choices(self) -> list[tuple[str, Row]]:
        """(value, row) for each value this selector allows, in the order a person should see them."""
        raise NotImplementedError

    def resolve(self, token: str) -> Any:
        return token

    def get(self, token: Any = None) -> Any:
        """The value a token names; left out, picked at a terminal. A list for a selector of many."""
        if self.many:
            tokens = (
                list(token)
                if token
                else pick_many(self.message, self.choices(), self.what, self.columns, self.checked, self.none)
            )
            return [self.resolve(t) for t in tokens]
        if token is None:
            token = pick(self.message, self.choices(), self.what, self.columns, self.current)
        return self.resolve(token)

    def complete(self, incomplete: str) -> list[tuple[str, str]]:
        """Shell completion: the allowed values that start with what is typed, or whose label does."""
        try:
            low = incomplete.lower()
            rows = [(v, listing.plain(cells)) for v, cells in self.choices()]
            return [(v, t) for v, t in rows if v.startswith(incomplete) or (low and low in t.lower())]
        except Exception:  # noqa: BLE001 - completion must never break the shell
            return []

    @property
    def arg(self) -> Any:
        """The Typer argument: optional, with this selector's help and completion."""
        kind = list[str] | None if self.many else str | None
        return Annotated[
            kind, typer.Argument(help=self.help, autocompletion=self.complete, show_default=False, metavar=None)
        ]


def _resolve_session(token: str):
    try:
        return _context().session(token)
    except Refused as e:
        raise fail(str(e)) from None


class Sessions(Selector):
    """Sessions on this machine: on the staff or not (`staff`), running or stopped (`running`), filed here (`here`),
    and passing `keep`. Staffers are listed first, then by last activity."""

    what = "a session"
    message = "Which session?"
    help = "A full ID, 8+ character prefix, bridge or job ID, title or staffer's name; picked at a terminal."
    columns = ("session", "name", "state", "folder")

    def __init__(
        self,
        *,
        staff: bool | None = None,
        running: bool | None = None,
        here: bool | None = None,
        keep: Callable = lambda _s: True,
        **kw,
    ):
        super().__init__(**kw)
        self.staff, self.running, self.here, self.keep = staff, running, here, keep

    def allows(self, s) -> bool:
        return (
            (self.staff is None or bool(s.staff_file) == self.staff)
            and (self.running is None or bool(s.runs) == self.running)
            and (self.here is None or bool(s.homes) == self.here)
            and self.keep(s)
        )

    def choices(self) -> list[tuple[str, Row]]:
        c = _context()
        found = sorted(
            (s for s in c.model.sessions.values() if self.allows(s)), key=lambda s: (not s.staff_file, -s.mtime)
        )
        return [
            (
                s.session_id,
                (listing.short_id(s.session_id), listing.name(label(s)[:40]), state_text(s), where(s, c.fs.home)),
            )
            for s in found
        ]

    def resolve(self, token: str):
        return _resolve_session(token)


class Staffers(Selector):
    """Staffers, as their session IDs: with a folder on this machine (`here`) or on machine `on`, with a scope or
    without (`scoped`), and passing `keep`."""

    what = "a staffer"
    message = "Which staffer?"
    help = "A staffer's name or full ID, or anything that names its session here; picked at a terminal."
    columns = ("name", "session", "scope", "lives on")

    def __init__(
        self,
        *,
        here: bool | None = None,
        on: str | None = None,
        scoped: bool | None = None,
        keep: Callable[[str], bool] = lambda _sid: True,
        **kw,
    ):
        super().__init__(**kw)
        self.here, self.on, self.scoped, self.keep = here, on, scoped, keep

    def choices(self) -> list[tuple[str, Row]]:
        c = _context()
        t = c.trust

        def allowed(sf) -> bool:
            return (
                (self.here is None or (sf.folder is not None) == self.here)
                and (self.on is None or any(h.lower() == self.on.lower() for h in sf.folders))
                and (self.scoped is None or (t.scope(sf.session) is not None) == self.scoped)
                and self.keep(sf.session)
            )

        return [
            (
                sf.session,
                (
                    listing.name(sf.name),
                    listing.short_id(sf.session),
                    listing.scope(t.scope(sf.session)),
                    listing.where(c, sf),
                ),
            )
            for sf in sorted(t.staff, key=lambda f: f.name)
            if allowed(sf)
        ]

    def complete(self, incomplete: str) -> list[tuple[str, str]]:
        """Completed by name, which is what a person types."""
        try:
            t = _context().trust
            ids = dict(self.choices())
            return [(sf.name, sf.session[:8]) for sf in t.staff if sf.session in ids and sf.name.startswith(incomplete)]
        except Exception:  # noqa: BLE001
            return []

    def resolve(self, token: str) -> str:
        if UUID.match(token):
            return token
        t = _context().trust
        if named := t.named(token):
            return named.session
        # An ID prefix, matched against the staff too, since a staffer that lives on another machine has no
        # session here to match.
        by_prefix = {sf.session for sf in t.staff if len(token) >= 8 and sf.session.startswith(token)}
        if len(by_prefix) == 1:
            return by_prefix.pop()
        return _resolve_session(token).id


class TrashEntries(Selector):
    what = "a trash entry"
    message = "Which trash entry?"
    help = "A trash entry, or 8+ characters of its session ID; picked at a terminal."
    columns = ("entry", "title", "trashed", "reason")

    def choices(self) -> list[tuple[str, Row]]:
        return [
            (
                e.name,
                (
                    listing.Text(e.name, style="cyan"),
                    (mf.get("title") or "-")[:40],
                    listing.trashed_at(mf),
                    listing.trash_reason(mf),
                ),
            )
            for e, mf in trash_ops.entries(_context().fs)
            if mf
        ]


class OpenItems(Selector):
    """Open items, by ULID, across every manager's file."""

    what = "an open item"
    message = "Which open item?"
    help = "An open item's ULID, or the last 6 or more characters of it; picked at a terminal."
    columns = ("item", "manager", "title", "state")

    def choices(self) -> list[tuple[str, Row]]:
        from ..ops import open_items as items_ops

        c = _context()
        found = sorted(
            ((o, i) for o, items in items_ops.every(c.trust.config).items() for i in items), key=lambda p: p[1]["id"]
        )
        return [
            (
                i["id"],
                (listing.item_id(i["id"]), listing.staffer_name(c, o), i.get("title", "")[:50], listing.item_state(i)),
            )
            for o, i in found
        ]

    def resolve(self, token: str) -> str:
        return token


class Projects(Selector):
    """Whose open items to list: a manager, or `all` for every manager's."""

    what = "a manager, or all"
    message = "Whose open items?"
    help = "A staffer: a manager's items, or those a specialist holds; picked at a terminal, with all."
    columns = ("manager", "scope", "lives on")

    def choices(self) -> list[tuple[str, Row]]:
        c = _context()
        t = c.trust
        managers = sorted((sf for sf in t.staff if t.scope(sf.session)), key=lambda f: f.name)
        return [("all", (listing.Text("all", style="bold"), "", ""))] + [
            (sf.session, (listing.name(sf.name), listing.scope(t.scope(sf.session)), listing.where(c, sf)))
            for sf in managers
        ]

    def resolve(self, token: str) -> str:
        if token == "all":
            return token
        return Staffers().resolve(token)


class Machines(Selector):
    """Machines trust.yaml describes; another one only, if `other`."""

    what = "a machine"
    message = "Which machine?"
    help = "A machine, as trust.yaml names it; picked at a terminal."
    columns = ("machine", "ssh")

    def __init__(self, *, other: bool = True, **kw):
        super().__init__(**kw)
        self.other = other

    def choices(self) -> list[tuple[str, Row]]:
        c = _context()
        here = c.machine.hostname
        return [
            (m.hostname, (listing.machine(m.hostname, here), listing.dim(m.ssh)))
            for m in c.trust.machines.values()
            if not (self.other and m.hostname.lower() == here.lower())
        ]


class OneOf(Selector):
    """One of a fixed set of values, each with what it means."""

    def __init__(self, options: dict[str, str], what: str, message: str, **kw):
        super().__init__(message=message, help=kw.pop("help", None) or f"One of {', '.join(options)}.", **kw)
        self.options, self.what = options, what

    def choices(self) -> list[tuple[str, Row]]:
        return [(k, (listing.name(k), listing.dim(v) if v else "")) for k, v in self.options.items()]

    def resolve(self, token: str) -> str:
        if token not in self.options:
            raise fail(f"refused: {self.what} is one of {', '.join(self.options)}, not {token!r}")
        return token


class Folder(Selector):
    """A folder on this machine, made absolute; browsed to at a terminal. The shell completes paths itself."""

    what = "the folder"
    message = "Which folder?"
    help = "A folder; browsed to at a terminal."

    def get(self, token: Path | str | None = None, start: Path | None = None) -> Path:
        if token is None:
            _need(self.what)
            home = start or _context().fs.home
            answer = questionary.path(self.message, only_directories=True, default=str(home) + "/").ask()
            if answer is None:
                raise typer.Exit(130)
            token = answer
        return given_folder(token)

    @property
    def arg(self) -> Any:
        return Annotated[Path | None, typer.Argument(help=self.help, file_okay=False, show_default=False)]


class Taggable(Selector):
    """What tags may go on: folders, those tagged on machine `host` (this one by default) and those sessions here
    are filed in, then this machine's sessions; each with its tags."""

    what = "a folder or a session"
    message = "Tag which folder or session?"
    help = "A folder (with a /, or starting ~ or .) or a session; picked at a terminal."
    columns = ("", "session", "folder or name", "tags")
    host: str | None = None

    def choices(self) -> list[tuple[str, Row]]:
        from ..trust import tilde

        c = _context()
        host = self.host or c.machine.hostname
        mc = c.trust.machines.get(host.lower())
        tagged = dict(c.trust.protected_raw.get(mc.hostname, [])) if mc else {}
        here = host.lower() == c.machine.hostname.lower()
        filed = {tilde(s.folder, c.fs.home) for s in c.model.sessions.values() if s.folder} if here else set()
        folders = [
            (f, (listing.dim("folder"), "", listing.name(f), listing.tag_set(tagged.get(f, ()))))
            for f in sorted(set(tagged) | filed)
        ]
        sessions = (
            [
                (
                    s.session_id,
                    (
                        listing.dim("session"),
                        listing.short_id(s.session_id),
                        listing.name(label(s)),
                        listing.tag_set(c.trust.session_tags.get(s.session_id, ())),
                    ),
                )
                for s in sorted(c.model.sessions.values(), key=lambda s: (not s.staff_file, -s.mtime))
            ]
            if here
            else []
        )
        return folders + sessions

    def resolve(self, token: str) -> Path | str:
        return target(token, self.host)


def target(token: str, host: str | None = None, kind: str | None = None) -> Path | str:
    """What a token names for tags: a folder (a Path; with a /, or starting with ~ or ., unless `kind` says), with
    ~ read as machine `host`'s home, or a session (its ID)."""
    from ..trust import expand

    folder = kind == "folder" or (kind is None and ("/" in token or token.startswith(("~", "."))))
    if not folder:
        return _resolve_session(token).id
    c = _context()
    mc = c.trust.machines.get((host or c.machine.hostname).lower())
    if host is None or mc is None:
        return given_folder(Path(token))
    return expand(token, mc.home)


class Text(Selector):
    """Free text, typed at a terminal, with a default to edit."""

    def __init__(self, message: str, what: str, default: str = "", **kw):
        super().__init__(message=message, **kw)
        self.what, self.default = what, default

    def get(self, token: str | None = None, default: str | None = None) -> str:
        if token is not None:
            return token
        _need(self.what)
        answer = questionary.text(self.message, default=self.default if default is None else default).ask()
        if answer is None:
            raise typer.Exit(130)
        return answer


class Windows(Selector):
    """The sessions running in claudestra's tmux, by their windows, and `all` for the whole tmux session."""

    what = "a session, or all"
    message = "Which session's window?"
    help = "The session whose window to open, or `all` for the whole tmux session; picked at a terminal."
    columns = ("session", "name")

    def __init__(self, *, socket: str | None = None, **kw):
        super().__init__(**kw)
        self.socket = socket

    def choices(self) -> list[tuple[str, Row]]:
        from ..runners import tmux as runner

        c = _context()
        rows: list[tuple[str, Row]] = [("all", (listing.name("all"), listing.dim("the whole tmux session")))]
        windows = runner.Tmux(self.socket).windows()
        return rows + [
            (w.session, (listing.short_id(w.session), listing.name(c.name_of(w.session) or w.name)))
            for w in windows
            if not w.dead
        ]

    def resolve(self, token: str) -> str | None:
        """The session's ID, or None for the whole tmux session."""
        return None if token == "all" else _resolve_session(token).id
