"""Changing trust.yaml, for the commands that change it (docs/architecture.md §6.1).

Each change is a named edit: a function from what the file holds (`schema.Trust`) to what it holds afterwards,
touching nothing else. `change` applies one through the file's declaration (config.TRUST), which writes only the
current layout, so a file in an older one is migrated first, at the user's terminal (`config migrate`), and gives
back the text before, which `restore` puts back.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .. import config
from ..context import Context
from ..errors import Refused
from ..schema import Machine, Permission, Session, TaggedFolder, Trust
from ..vocabulary import Scope, Tag

Edit = Callable[[Trust], Trust]

# --- the edits -----------------------------------------------------------------------------------------------------


def _session(trust: Trust, sid: str, scope: Scope | None, tags: list[Tag] | None) -> Trust:
    """The session's entry holding this scope and these tags, in its place or at the end; with neither, no entry."""
    sessions = dict(trust.sessions)
    if scope is None and not tags:
        sessions.pop(sid, None)
    else:
        sessions[sid] = Session(scope=scope, tags=tags or None)
    return trust.model_copy(update={"sessions": sessions})


def _machine(trust: Trust, host: str, edit: Callable[[Machine], Machine]) -> Trust:
    """The machine `host` names, whatever its case, as `edit` leaves it."""
    key = next(k for k in trust.machines if k.lower() == host.lower())
    return trust.model_copy(update={"machines": trust.machines | {key: edit(trust.machines[key])}})


def set_scope(sid: str, scope: Scope | None) -> Edit:
    """The session's scope becomes `scope`, or with None it has none; its tags stay."""

    def edit(trust: Trust) -> Trust:
        was = trust.sessions.get(sid)
        return _session(trust, sid, scope, was.tags if was else None)

    return edit


def set_session_tags(sid: str, tags: list[Tag]) -> Edit:
    """The session's own tags become `tags`; its scope stays."""

    def edit(trust: Trust) -> Trust:
        was = trust.sessions.get(sid)
        return _session(trust, sid, was.scope if was else None, tags)

    return edit


def set_folder_tags(host: str, folder: str, tags: list[Tag]) -> Edit:
    """The tags of `folder` on `host`, as trust.yaml writes the folder, become `tags`; with none, it is no longer
    a tagged folder."""

    def retagged(machine: Machine) -> Machine:
        if not tags:
            listed = [e for e in machine.protected if e.folder != folder]
        elif any(e.folder == folder for e in machine.protected):
            listed = [TaggedFolder(folder=folder, tags=tags) if e.folder == folder else e for e in machine.protected]
        else:
            listed = [*machine.protected, TaggedFolder(folder=folder, tags=tags)]
        return machine.model_copy(update={"protected": listed})

    return lambda trust: _machine(trust, host, retagged)


def set_autostart(host: str, sid: str, starts: bool) -> Edit:
    """Whether the login unit of `host` starts the session."""

    def listed(machine: Machine) -> Machine:
        others = [s for s in machine.autostart if s != sid]
        return machine.model_copy(update={"autostart": [*others, sid] if starts else others})

    return lambda trust: _machine(trust, host, listed)


def add_machine(host: str, home: Path, machine_id: str, ssh: str | None) -> Edit:
    """The machine `host` is described: its home, its derived ID, and its ssh address if it accepts connections."""
    machine = Machine(home=str(home), machine_id=machine_id, ssh=ssh or None)
    return lambda trust: trust.model_copy(update={"machines": trust.machines | {host: machine}})


def remove_machine(host: str) -> Edit:
    """The machine `host` names, whatever its case, is no longer described."""
    return lambda trust: trust.model_copy(
        update={"machines": {k: v for k, v in trust.machines.items() if k.lower() != host.lower()}}
    )


def set_permissions(changes: dict[str, Permission]) -> Edit:
    """Each action's departures from its default rule become the ones given, in its place or at the end; an
    action given none has its default rule again."""

    def edit(trust: Trust) -> Trust:
        permissions = trust.permissions | changes
        return trust.model_copy(update={"permissions": {k: v for k, v in permissions.items() if v.allow or v.deny}})

    return edit


def reset_permissions() -> Edit:
    """Every action has its default rule again."""
    return lambda trust: trust.model_copy(update={"permissions": {}})


def rename_session(old: str, new: str) -> Edit:
    """What trust.yaml says of the session `old` (its scope, its tags, where it starts at login) it says of `new`."""

    def edit(trust: Trust) -> Trust:
        return trust.model_copy(
            update={
                "sessions": {(new if sid == old else sid): entry for sid, entry in trust.sessions.items()},
                "machines": {
                    host: machine.model_copy(update={"autostart": [new if s == old else s for s in machine.autostart]})
                    for host, machine in trust.machines.items()
                },
            }
        )

    return edit


# --- applying them to this machine's file ----------------------------------------------------------------------------


def change(edit: Edit) -> str | None:
    """Apply `edit` to trust.yaml and write it back, each session ID followed by its current name; returns the
    text before, for `restore` (None if there was no file)."""
    c = Context.current()
    return config.TRUST.change(c.trust.trust_file, edit, c.name_of)


def restore(before: str | None) -> None:
    """Put trust.yaml back as it was before a change."""
    config.TRUST.restore(Context.current().trust.trust_file, before)


def shown() -> str:
    """trust.yaml as claudestra would write it now, from what it reads of it, with names current."""
    c = Context.current()
    read = config.TRUST.read(c.trust.trust_file)
    if read.value is None:
        raise Refused("; ".join(read.errors))
    return config.TRUST.text(read.value, c.name_of)
