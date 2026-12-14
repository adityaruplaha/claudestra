"""`claudestra staff local-folder assign`: give a staffer whose session lives on another machine a folder on this
one, in its staff file, so that it can be moved or fetched here and is listed with a folder. Only for a staffer
that lives elsewhere: one that lives here has its folder from where its session is filed, and `session move`
changes it; `local-folder remove` takes the folder away again. Not for a device scope while the user's preference
`device-scopes-machine-bound` holds; with it off, a device scope gets a warning. The user's, and a device scope's
(its relation to such a staffer is `device over a visitor`), since the device scope answers for what is on its
machine. A folder here does not put the staffer under this machine's device scope: it still answers to the
machine it lives on."""

from __future__ import annotations

from pathlib import Path

from ..errors import Refused, Unchanged
from ..ops import preferences as prefs
from ..ops import staff as staff_ops
from ..ops.common import Logged
from ..plan import Plan, note
from ..portable import given_folder
from ..trust import tilde
from ..vocabulary import Relation, Scope
from .base import SessionAction
from .permissions import Relations


class AssignLocalFolder(SessionAction):
    """On a staffer (claudestra.session.Staffer), whose staff file it changes."""

    verb = "staff local-folder assign"
    who = Relations(frozenset({Relation.USER, Relation.D_VISITOR}))
    needs = []
    reversible = True

    def __init__(self, staffer, folder: Path):
        super().__init__(staffer)
        self.folder = given_folder(folder)
        self.before: str | None = None

    @property
    def staffer(self):
        return self.object

    def check(self) -> None:
        st, host = self.staffer, self.context.machine.hostname
        if st.resident:
            raise Refused(
                f"{st.staff_name!r} lives on {host}, so its folder is where its session is filed; `session move` changes it"
            )
        if st.scope == Scope.DEVICE and prefs.device_scopes_bound(self.context.trust.config):
            raise Refused(f"{st.staff_name!r} is a device scope, bound to its own machine ({prefs.UNBIND})")
        if not self.folder.is_dir():
            raise Refused(f"{self.folder} is not a folder on {host}")
        if st.staff_file.folder == self.folder:
            raise Unchanged(f"{st.staff_name!r} already has {tilde(self.folder, self.context.fs.home)} on {host}")

    def plan(self) -> Plan:
        """The facts are the folder it gets on this machine."""
        sf, c = self.staffer.staff_file, self.context
        old = tilde(sf.folder, c.fs.home) if sf.folder else "none"
        name = self.staffer.staff_name
        warn = (
            [note(f"warning: {name!r} is a device scope; it gets a folder on a machine it does not run on")]
            if self.staffer.scope == Scope.DEVICE
            else []
        )
        change = f"staff file {sf.file.name}: folder on {c.machine.hostname} {old} -> {tilde(self.folder, c.fs.home)}"
        return Plan.of([*warn, change], self.folder)

    def apply(self, plan: Plan) -> None:
        st, c = self.staffer, self.context
        self.before = staff_ops.set_folder(st.staff_file.file, c.machine.hostname, plan.facts, c.fs.home)

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged(self.staffer.id, tilde(plan.facts, self.context.fs.home))

    def undo(self) -> None:
        staff_ops.restore(self.staffer.staff_file.file, self.before)
        self.context.refresh()
