"""`claudestra staff local-folder remove`: take this machine's folder out of the staff file of a staffer whose
session lives on another machine, undoing `local-folder assign`. Only for a staffer that lives elsewhere, whose
staff file then names that machine's folder too, so that it keeps one. Whose it is, is as for assign."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops import staff as staff_ops
from ..ops.common import log
from ..trust import tilde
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
        self.before: str | None = None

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
        gone = st.staff_file.folder
        self.before = staff_ops.remove_folder(st.staff_file.file, host)
        log(self.subject, "local-folder remove", st.id, tilde(gone, self.context.fs.home))

    def undo(self) -> None:
        staff_ops.restore(self.staffer.staff_file.file, self.before)
        self.context.refresh()
