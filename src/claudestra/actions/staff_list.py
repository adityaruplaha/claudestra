"""`claudestra staff list`: the staff, on every machine, and who each staffer answers to (anyone)."""

from __future__ import annotations

from dataclasses import dataclass

from ..trust import StaffFile
from ..vocabulary import Scope
from .base import ReadOnlyAction


@dataclass
class Staff:
    staff: list[StaffFile]  # by name
    lives_here: set[str]  # the sessions whose transcripts are on this machine
    answers_to: dict[str, str | None]  # per staffer, the session it answers to where it lives: None for the user


class StaffList(ReadOnlyAction):
    """The staffers with one of `scopes`, where any is given, and of the residency asked for: living on this
    machine, on another, or on another with a folder here. The residency filters add to each other."""

    verb = "staff list"

    def __init__(
        self,
        scopes: frozenset[Scope] | None = None,
        resident: bool = False,
        non_resident: bool = False,
        visitors: bool = False,
    ):
        super().__init__()
        self.scopes, self.resident, self.non_resident, self.visitors = scopes, resident, non_resident, visitors

    def run(self) -> Staff:
        t = self.context.trust
        lives_here = set(self.context.model.sessions)

        def wanted(sf: StaffFile) -> bool:
            if self.scopes is not None and t.scope(sf.session) not in self.scopes:
                return False
            if not (self.resident or self.non_resident or self.visitors):
                return True
            home = sf.session in lives_here
            visiting = not home and sf.folder is not None
            return (self.resident and home) or (self.non_resident and not home) or (self.visitors and visiting)

        staff = sorted((sf for sf in t.staff if wanted(sf)), key=lambda f: f.name)
        bosses = {sf.session: t.boss(sf, lives_here) for sf in staff}
        return Staff(staff, lives_here, {sid: b.session if b else None for sid, b in bosses.items()})
