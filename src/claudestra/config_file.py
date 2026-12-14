"""One way to read, write, version and change each kind of file claudestra keeps (docs/architecture.md §6.1).

A `ConfigFile` declares a kind once: its layout and steps (layouts.py), the pydantic model of what it holds, its
header, the wording of its failures and what a failure costs. Everything that reads or writes a file of that kind
goes through it, so the rest of claudestra holds the model and never the plain data:

- `read` parses the file, brings an older layout to the current one in memory, and validates it into the model,
  entry by entry where the kind allows, reporting what does not read.
- `write` validates the model, refuses to write over a file in a layout other than the current one, serialises it
  and replaces the file atomically. What is written is read back before it replaces anything.
- `change` reads, applies an edit (a function from the model to the new one) and writes, returning the file's
  text before; `restore` puts that text back, for an undo.
- `migrate` writes a file in the current layout, afresh: the one writer that may replace an older layout.

A model's own serialisation says what is written of it; the layout's version is written by the mechanism, and a
file in the first layout carries none.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from . import schema
from .errors import Refused
from .layouts import Layout
from .portable import atomic_write_text

Comment = Callable[[str], str | None]  # what to write beside a key a kind annotates; None for nothing
Dump = Callable[[dict[str, Any], Comment], str]


def no_comment(key: str) -> None:
    """Nothing to say beside any key."""
    return None


def yaml_text(data: dict[str, Any], comment: Comment) -> str:
    """Plain data as YAML, its keys in the order given."""
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def file_name(path: Path) -> str:
    return path.name


def in_its_folder(path: Path) -> str:
    """A file named by a session's ID, said with the folder that tells its kind: `staff.d/<ID>.yaml`."""
    return f"{path.parent.name}/{path.name}"


@dataclass(frozen=True)
class Read[M: BaseModel]:
    """A config file as it was read."""

    value: M | None  # what it holds, less what did not read; None where the file as a whole does not read
    version: int | None  # the layout it is written in; None where it cannot be told
    changed: list[str]  # what bringing it to the current layout changes, a line each
    errors: list[str]  # what does not read in it, a line each
    text: str | None  # the file as written; None where there is none


@dataclass(frozen=True)
class ConfigFile[M: BaseModel]:
    """A kind of config file."""

    layout: Layout
    model: type[M]
    header: str = ""  # the comment lines claudestra begins it with
    wording: Mapping[str, str] = field(default_factory=dict)  # what a failure in each part of it says
    entry: Callable[[tuple], tuple] = lambda loc: ()  # the part of a failure's location that names its entry
    unknown: str = "is not something this file holds"  # what a key it does not hold is told
    misplaced: Mapping[str, str] = field(default_factory=dict)  # keys that belong elsewhere, each with where
    unreadable: str = "{label}: {reason}"  # what a file that does not parse is told
    whole: bool = False  # a failure anywhere costs the whole file, where otherwise it costs its entry
    mends: bool = False  # writing it drops what does not read, where otherwise that is fixed by hand first
    keeps_comments: bool = False  # a change keeps the file's own comment lines, where otherwise the header is written
    label: Callable[[Path], str] = file_name  # how a file of the kind is named in a message
    load: Callable[[str], Any] = yaml.safe_load
    dump: Dump = yaml_text

    # --- reading -----------------------------------------------------------------------------------------

    def read(self, path: Path) -> Read[M]:
        """The file at `path`; one that is not there reads as an empty one in the current layout."""
        label = self.label(path)
        if not path.is_file():
            return self._validated({}, label, self.layout.version, None)
        try:
            text = path.read_text()
        except (OSError, ValueError) as e:
            return Read(None, None, [], [self.unreadable.format(label=label, reason=e)], None)
        return self.parse(text, label)

    def parse(self, text: str, label: str) -> Read[M]:
        """The text of a file of this kind, read as `read` reads it."""
        try:
            raw = self.load(text)
        except (yaml.YAMLError, ValueError) as e:
            return Read(None, None, [], [self.unreadable.format(label=label, reason=e)], text)
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            return Read(None, None, [], [self.unreadable.format(label=label, reason="must be a mapping")], text)
        errors = [f"{label}: {why}" for key, why in self.misplaced.items() if key in raw]
        try:
            version = self.layout.version_of(raw)
        except Refused as e:
            return Read(None, None, [], [*errors, str(e)], text)
        try:
            raw, changed = self.layout.upgrade(raw, label)
        except Refused as e:
            return Read(None, version, [], [*errors, str(e)], text)
        return self._validated(raw, label, version, text, changed, errors)

    def _validated(
        self,
        raw: dict[str, Any],
        label: str,
        version: int,
        text: str | None,
        changed: list[str] | None = None,
        errors: list[str] | None = None,
    ) -> Read[M]:
        errors = errors or []
        data = {k: v for k, v in raw.items() if k != "version" and k not in self.misplaced}
        value = schema.read(self.model, data, label, errors, self.wording, self.entry, self.unknown, not self.whole)
        return Read(value, version, changed or [], errors, text)

    def current(self, path: Path) -> tuple[M, str | None]:
        """What the file holds, for a change of it, and its text before. Refused unless the file is in the current
        layout and, for a kind that does not mend, reads whole."""
        r = self.read(path)
        self._gate(path, r)
        return self._sound(path, r), r.text

    def _gate(self, path: Path, r: Read[M]) -> None:
        """The one check that a file about to be written over is in the layout this claudestra writes."""
        label = self.label(path)
        if r.version is None:
            raise Refused(r.errors[0])
        if r.version > self.layout.version:
            raise Refused(f"{label} is version {r.version}, newer than this claudestra; update claudestra")
        if r.version < self.layout.version:
            raise Refused(
                f"{label} is version {r.version}; the user brings it to version {self.layout.version} with "
                "`claudestra config migrate` at a terminal before anything in it changes"
            )

    def _sound(self, path: Path, r: Read[M]) -> M:
        if r.value is None or (r.errors and not self.mends):
            raise Refused(f"{'; '.join(r.errors)}; fix {self.label(path)} by hand before anything in it changes")
        return r.value

    # --- writing -----------------------------------------------------------------------------------------

    def text(self, value: M, comment: Comment = no_comment, head: str | None = None) -> str:
        """The file as claudestra writes `value`: the header (or `head` in its place), then what the model's own
        serialisation gives, under the layout's version from the second layout on."""
        data = self._written(value)
        if self.layout.version > 1:
            data = {"version": self.layout.version, **data}
        return (self.header if head is None else head) + self.dump(data, comment)

    @staticmethod
    def _written(value: BaseModel) -> dict[str, Any]:
        return value.model_dump(mode="json", by_alias=True)

    def write(self, path: Path, value: M, comment: Comment = no_comment) -> str | None:
        """Write the file to hold `value`; returns its text before (None if there was none), for `restore`."""
        r = self.read(path)
        if r.text is not None:
            self._gate(path, r)
        self._put(path, value, comment, r.text)
        return r.text

    def change(self, path: Path, edit: Callable[[M], M], comment: Comment = no_comment) -> str | None:
        """Apply `edit` to what the file holds and write it back; returns its text before, for `restore`."""
        value, before = self.current(path)
        self._put(path, edit(value), comment, before)
        return before

    def migrate(self, path: Path, comment: Comment = no_comment) -> tuple[str | None, list[str]]:
        """Write the file afresh in the current layout, under the header alone; (its text before, what bringing it
        to the layout changed)."""
        r = self.read(path)
        self._put(path, self._sound(path, r), comment, None)
        return r.text, r.changed

    def restore(self, path: Path, before: str | None) -> None:
        """Put the file back as it was before a change: its text, or with None, no file."""
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, before)

    def _put(self, path: Path, value: M, comment: Comment, before: str | None) -> None:
        head = None
        if self.keeps_comments and before is not None:
            head = "".join(line for line in before.splitlines(keepends=True) if line.startswith("#"))
        text = self.text(value, comment, head)
        label = self.label(path)
        back = self.parse(text, label)
        if back.value is None or back.errors or self._written(back.value) != self._written(value):
            why = f" ({'; '.join(back.errors)})" if back.errors else ""
            raise Refused(
                f"claudestra would write a {path.name} that does not read back as intended{why}; nothing changed"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, text)

    # --- what `config migrate` and `config check` ask ----------------------------------------------------

    def outdated(self, r: Read[M]) -> bool:
        """Whether the file is in an older layout than this claudestra writes."""
        return r.version is not None and r.version < self.layout.version

    def foreign(self, r: Read[M]) -> bool:
        """Whether a file whose comments a change keeps was not written by claudestra, by its missing header."""
        return self.keeps_comments and r.text is not None and not r.text.startswith(self.header)
