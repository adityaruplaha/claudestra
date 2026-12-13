"""`claudestra staff autostart`: which staffers a machine's login unit starts. The user's; on its own
machine, for a device scope the user allows it in trust.yaml's `permissions`."""

from __future__ import annotations

from ..errors import Refused, Unchanged
from ..ops import trust_file
from ..session import Session
from ..vocabulary import Relation
from .base import Action
from .permissions import Relations, on_this_machine


class StaffAutostart(Action):
    verb = "staff autostart"
    who = Relations(
        frozenset({Relation.USER}), frozenset({Relation.D_MANAGER, Relation.D_UNMANAGED, Relation.D_MANAGED})
    )
    needs: list[str] = []
    reversible = True

    def __init__(self, session_id: str, add: bool, host: str | None = None):
        super().__init__(session_id)
        self.add, self.host = add, host
        self.before: str | None = None

    @property
    def session(self) -> Session:
        """The staffer it is about, which its rule asks the subject's relation to."""
        return self.context.session(self.object)

    def _host(self) -> str:
        return self.host or self.context.machine.hostname

    def check(self) -> None:
        c, sid, host = self.context, self.object, self._host()
        mc = c.trust.machines.get(host.lower())
        if mc is None:
            raise Refused(f"{host} is not under machines in trust.yaml; add it with `claudestra machine add`")
        if self.add:
            sf = c.trust.staff_file(sid)
            if sf is None or not any(h.lower() == host.lower() for h in sf.folders):
                raise Refused(f"{sid} is not a staffer with a folder on {host}, so its login unit could not start it")
            if sid in mc.autostart:
                raise Unchanged(f"{sid} already starts at login on {host}")
        elif sid not in mc.autostart:
            raise Unchanged(f"{sid} does not start at login on {host}")

    def authorize(self) -> None:
        super().authorize()
        on_this_machine(self, self.object, self._host())

    def describe(self) -> list[str]:
        sid = self.object
        how = "starts" if self.add else "no longer starts"
        return [f"trust.yaml: {sid} ({self.context.name_of(sid) or '-'}) {how} at login on {self._host()}"]

    def run(self) -> None:
        c, sid, host = self.context, self.object, self._host()

        def edit(raw: dict) -> None:
            mc = next(v for k, v in raw["machines"].items() if str(k).lower() == host.lower())
            listed = mc.setdefault("autostart", [])
            if self.add:
                listed.append(sid)
            else:
                listed.remove(sid)

        self.before = trust_file.change(c.trust.trust_file, edit, c.name_of)

    def undo(self) -> None:
        trust_file.restore(self.context.trust.trust_file, self.before)
        self.context.refresh()
