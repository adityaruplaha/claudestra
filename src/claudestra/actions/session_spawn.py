"""`claudestra session spawn`: begin a new session in a folder, in claudestra's tmux, with Remote Control on.

The session's ID is chosen here, so it can be named and reached from the moment it starts. It takes a
first prompt and a name, and with `--staff` is hired into the folder as a specialist; scope stays the
user's to grant (`trust`). A session spawned by a session is always hired, with its brief, so that its
spawner can run it and it writes a transcript at once; only the user spawns a session off the staff. It
starts in the user's default permission mode, whatever the spawner's. If it exits at once, its hire is
taken back.

Who may spawn is worked out from the folder, as the relation the subject would have to the new session:
the user, anywhere; a device scope, anywhere on its machine, protected folders included; a manager, inside
its own folder. Where a manager holds the folder, the device scope does not spawn there itself: it asks that
manager, by message, to spawn the specialist, so the work starts under the manager that will run it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from ..errors import Refused
from ..ops.common import Logged, Undo
from ..ops.rename import check_name
from ..plan import Plan
from ..portable import given_folder
from ..runners import Launch, StartResult, planned, sentence
from ..runners import tmux as runner
from ..schema import CLAUDE_DEFAULTS, LaunchSettings
from ..session import Session
from ..vocabulary import Kind, Outcome, Relation
from .base import SessionAction
from .permissions import ToFolder, relation_to_folder
from .session_start import starting
from .staff_hire import Hire
from .steps import Part, Steps


@dataclass(frozen=True)
class Spawned:
    """What a spawn did: how the new session's start ended, its ID, and whether its hire was taken back."""

    start: StartResult
    session: str
    unhired: bool = False


class Spawn(SessionAction):
    verb = "session spawn"
    who = ToFolder(frozenset({Relation.USER, Relation.MANAGER, Relation.D_UNMANAGED}))
    needs = ["pid-files", "proc-start", "remote-control"]

    def __init__(
        self,
        folder: Path,
        prompt: str | None = None,
        name: str | None = None,
        staff: bool = False,
        description: str | None = None,
        settings: LaunchSettings = CLAUDE_DEFAULTS,
    ):
        super().__init__(Session(str(uuid.uuid4())))
        self.folder = given_folder(folder)
        self.prompt = (prompt or "").strip() or None
        self.settings = settings
        self.name = check_name(name) if name else None
        self.staff, self.description = staff, (description or "").strip()
        self.hire: Hire | None = None  # how it is hired, when it is spawned onto the staff

    @property
    def folder_here(self) -> Path:
        return self.folder

    def check(self) -> None:
        if self.subject.kind != Kind.HUMAN:
            self.staff = True  # a session's spawn is always hired, so that its spawner can run it
        if not self.folder.is_dir():
            raise Refused(f"{self.folder} is not a folder")
        if not self.staff:
            if self.description:
                raise Refused("--description is for a staffer; add --staff")
            return
        if not self.name:
            raise Refused("a staffer needs a name, and a session's spawn is always a staffer; give one with --name")
        if not self.prompt:
            raise Refused("a staffer is spawned with its brief; give it with --prompt")
        self.hire = Hire(self.session, self.name, self.folder, self.description, new=True)
        self.hire.check()

    def authorize(self) -> None:
        if relation_to_folder(self.subject, self.folder, self.session.id) == Relation.D_MANAGED:
            managers = ", ".join(
                repr(m.name) for m in self.context.trust.managers_of(self.folder, self.context.model.sessions)
            )
            raise Refused(
                f"{managers} manages {self.folder}; ask it by message to spawn the specialist there, "
                "so the work starts under the manager that will run it"
            )
        super().authorize()
        if self.hire:
            self.hire.authorize()

    @property
    def launch(self) -> Launch:
        return Launch(
            self.session.id,
            self.name or self.session.id[:8],
            self.folder,
            new=True,
            prompt=self.prompt,
            settings=self.settings,
        )

    def plan(self) -> Plan:
        """The facts are what the start would run, and its hire's plan where it is hired."""
        c = self.context
        would = runner.plan_start(c.fs, c.machine.hostname, c.tmux, self.launch, c.claude)
        hire = self.hire.plan() if self.hire else None
        return Plan((planned(would), *(hire.items if hire else ())), (would, hire))

    def apply(self, plan: Plan) -> Spawned:
        would, _ = plan.facts
        hire = [Part(self.hire)] if self.hire else []  # first, so that the session is a staffer from its first turn
        with Undo() as undo:
            *_, result = Steps([*hire, *starting(self.launch, would)]).run(undo)
            unhired = bool(self.hire) and result.kind is Outcome.EXITED  # it never ran, so it is no staffer
            if unhired and (stuck := undo.unwind()):
                raise Refused(f"it exited at once, and its hire could not be taken back: {'; '.join(stuck)}")
        return Spawned(result, self.session.id, unhired)

    def logged(self, plan: Plan, result: Spawned) -> Logged:
        hired = f"; hired as {self.name!r}" if self.hire and not result.unhired else ""
        return Logged(self.session.id, spawned_line(result) + hired, result.start.kind)


def spawned_line(result: Spawned) -> str:
    """How a spawned session's start ended, as the line a person reads."""
    return sentence(result.start) + ("; its hire is taken back" if result.unhired else "")
