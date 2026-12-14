"""`claudestra whoami`: who is calling, what it runs under, and what it may do."""

from __future__ import annotations

from dataclasses import dataclass

from ..caller import Caller
from ..errors import Refused
from ..proctree import ClaudeProc
from ..proctree import describe as describe_chain
from ..session import Session
from ..trust import tilde
from ..vocabulary import Kind, Relation, RuleName
from .base import ReadOnlyAction
from .permissions import Relations, matrix, require_on_session

VERBS = ("session start", "session stop", "session type", "session rename", "session move", "staff dismiss")


@dataclass
class Identity:
    subject: Caller
    restricted: bool  # a Claude process is in the chain, so what is the user's alone is refused
    chain: list[ClaudeProc]  # every Claude process in the chain, nearest first
    described: list[str]  # the whole process chain, as claudestra judged the caller by it, a line for each process
    managed_by: str | None  # for a staffer: who it answers to
    may: dict[str, list[str]]  # per verb, the staffers it may take it on
    spawn_in: str  # where it may spawn and hire sessions


class Whoami(ReadOnlyAction):
    verb = "whoami"

    def run(self) -> Identity:
        c = self.context
        subject = c.subject
        me = c.trust.staff_file(subject.session)
        rules = matrix()
        on_sessions = {v: rule for v in VERBS if isinstance(rule := rules[RuleName(v)], Relations)}
        may = {
            v: [a.name for a in c.trust.staff if _may(v, rule.effective(RuleName(v)), subject, Session(a.session))]
            for v, rule in on_sessions.items()
        }
        return Identity(
            subject,
            c.restricted,
            c.chain,
            describe_chain(c.fs, c.origin.procs),
            c.trust.managed_by(me, c.model.sessions) if me else None,
            may,
            _spawn_in(c, subject),
        )


def _spawn_in(c, subject: Caller) -> str:
    """Where the subject may spawn and hire sessions, as `spawn` and `hire` work it out from the folder."""
    if subject.kind == Kind.HUMAN:
        return "nowhere (restricted mode)" if c.restricted else "anywhere"
    if subject.kind == Kind.DEVICE:
        return f"anywhere on {c.machine.hostname} that no manager holds; elsewhere, ask that manager"
    if subject.kind == Kind.FOLDER and subject.folder is not None:
        return f"inside {tilde(subject.folder, c.fs.home)}"
    return "nowhere"


def _may(verb: str, allowed: frozenset[Relation], subject: Caller, session: Session) -> bool:
    try:
        require_on_session(verb, subject, session, allowed)
    except Refused:
        return False
    return True
