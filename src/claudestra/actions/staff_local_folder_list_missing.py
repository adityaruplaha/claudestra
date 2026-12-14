"""`claudestra staff local-folder list-missing`: the staffers that live on another machine and have no folder on
this one (anyone). A device scope is left out while the user's preference binds device scopes to their own
machines."""

from __future__ import annotations

from ..ops import preferences as prefs
from ..trust import StaffFile
from ..vocabulary import Scope
from .base import ReadOnlyAction


class MissingLocalFolders(ReadOnlyAction):
    verb = "staff local-folder list-missing"

    def run(self) -> list[StaffFile]:
        c, t = self.context, self.context.trust
        bound = prefs.device_scopes_bound(t.config)
        return sorted(
            (
                sf
                for sf in t.staff
                if sf.folder is None
                and sf.session not in c.model.sessions
                and not (bound and t.scope(sf.session) == Scope.DEVICE)
            ),
            key=lambda f: f.name,
        )
