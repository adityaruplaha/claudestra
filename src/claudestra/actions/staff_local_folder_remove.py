"""`claudestra staff local-folder remove`: take this machine's folder out of the staff file of a staffer whose
session lives on another machine, undoing `local-folder assign`. Only for a staffer that lives elsewhere, whose
staff file then names that machine's folder too, so that it keeps one. Whose it is, is as for assign."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops.common import log
from ..trust import tilde, update_staff_file
from .base import SessionAction
from .staff_local_folder_assign import AssignLocalFolder


class RemoveLocalFolder(SessionAction):
    """On a staffer (claudestra.session.Staffer), whose staff file it changes."""

    verb = "staff local-folder remove"
    who = AssignLocalFolder.who
    needs = []
    reversible = True

    def __init__(self, staffer):
        super().__init__(staffer)
        self.old: dict | None = None

    @property
    def staffer(self):
        return self.object

    def check(self) -> None:
        st, host = self.staffer, self.context.machine.hostname
        if st.resident:
            raise Refused(f"{st.staff_name!r} lives on {host}, so its folder here is where its session is filed")
        if st.staff_file.folder is None:
            raise Unchanged(f"{st.staff_name!r} has no folder on {host}")

    def describe(self) -> list[str]:
        sf, c = self.staffer.staff_file, self.context
        return [f"staff file {sf.file.name}: folder on {c.machine.hostname} {tilde(sf.folder, c.fs.home)} removed"]

    def run(self) -> None:
        st, host = self.staffer, self.context.machine.hostname
        self.old, gone = dict(st.staff_file.folders), st.staff_file.folder
        kept = {h: f for h, f in self.old.items() if str(h).lower() != host.lower()}
        update_staff_file(st.staff_file.file, lambda raw: raw.__setitem__("folder", kept))
        log(self.subject, "local-folder remove", st.id, tilde(gone, self.context.fs.home))

    def undo(self) -> None:
        old = self.old
        update_staff_file(self.staffer.staff_file.file, lambda raw: raw.__setitem__("folder", old))
        self.context.refresh()
