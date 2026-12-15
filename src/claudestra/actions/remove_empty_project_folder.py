"""Remove a project folder under ~/.claude/projects/ that holds nothing (audit_errors.EmptyProjectFolder), as a move,
a trash or a send leaves once it has taken a session's files away. `audit --fix` takes it for every one the audit
finds.

It removes the folder only while it is empty, by rmdir (ops/project_folders.py), so it deletes nothing and narrows no
one's reach, and anyone may take it. It leaves alone the folder of a session that runs, which has not written its
transcript there yet. Making the folder again puts it back.
"""

from __future__ import annotations

from ..errors import Refused
from ..ops import project_folders
from ..ops.common import Logged
from ..plan import Plan
from .base import FS_CHECKS, Action
from .permissions import Anyone


class RemoveEmptyProjectFolder(Action):
    """On a project folder, by its name under ~/.claude/projects/."""

    verb = "remove-empty-project-folder"
    who = Anyone("it removes only a folder that holds nothing")
    needs = FS_CHECKS  # the sessions that run, and the folder each files its sessions in
    reversible = True

    def __init__(self, slug_name: str):
        super().__init__(slug_name)

    @property
    def slug_name(self) -> str:
        return self.object

    def check(self) -> None:
        c = self.context
        if not project_folders.empty(c.fs.projects / self.slug_name):
            raise Refused(f"the project folder {self.slug_name} is not there, or holds something")
        if run := next((r for r in c.model.runs if r.cwd and c.fs.filed_slug(r.cwd) == self.slug_name), None):
            raise Refused(f"session {run.session_id} runs in {run.cwd} (pid {run.pid}), whose project folder it is")

    def plan(self) -> Plan:
        """The facts are the folder's name."""
        return Plan.of([f"remove the empty project folder {self.slug_name}"], self.slug_name)

    def apply(self, plan: Plan) -> None:
        project_folders.remove_empty(self.context.fs, plan.facts)

    def logged(self, plan: Plan, result: None) -> Logged:
        return Logged(plan.facts, "removed the empty project folder")

    def undo(self) -> None:
        project_folders.make(self.context.fs, self.slug_name)
        self.context.refresh()
