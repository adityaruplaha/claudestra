"""What `claudestra audit` finds: one class per kind of problem, each with what it is about and why.

These are findings only, as data. The kinds claudestra can fix safely, each with the action that fixes it, are
named where `audit --fix` takes them (actions/fix_audit.py). The rest are reported for the user to settle, since
fixing them means a judgement (which copy of a fork is the session, which of two stores owns a file) that
claudestra does not make.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar


@dataclass
class AuditError:
    report: ClassVar[str]  # the audit report that finds it
    subject: str  # what it is about: a session ID, a path, a slug
    detail: str


class Fork(AuditError):
    report = "forks"  # one history copied into several transcripts


class SubagentCopy(AuditError):
    report = "subagents"  # a subagent transcript whose records end under another session


class Symlink(AuditError):
    report = "links"  # a store holding a symlink, possibly dangling


class BrokenRedirect(AuditError):
    report = "redirects"  # a workspace folder's .session-aliases pointing nowhere useful


class TwoHomes(AuditError):
    report = "two-homes"  # one session filed under two slugs


class ManyRuns(AuditError):
    report = "runs"  # one session hosted by several live processes


class Orphan(AuditError):
    report = "orphans"  # a store or folder with no transcript behind it


class EmptyProjectFolder(AuditError):
    """A project folder under ~/.claude/projects/ that holds nothing at all, as a move, a trash or a send leaves
    once it has taken a session's files away. One that holds anything, even with no sessions, is an Orphan."""

    report = "orphans"


class Stale(AuditError):
    report = "stale"  # a pid file, key or socket of a process that is gone


class OrphanJob(AuditError):
    report = "jobs"  # a background job whose session has no transcript here


class SharedSlug(AuditError):
    report = "slugs"  # several folders filing their sessions under one slug


class StaleConfig(AuditError):
    report = "config"  # a ~/.claude.json entry for a folder or session that is gone


class LostStaffer(AuditError):
    """A staffer whose conversation is gone (model.lost_staffer). Not fixed by `audit --fix`, since the fix,
    `claudestra staff rotate` then `session start`, needs a brief."""

    report = "staff"


class StrayItems(AuditError):
    """Open items no one keeps: a file whose manager is off the staff, has lost its scope or its conversation, or
    an item held by, or waiting on, a staffer no longer on the staff. Reported for the user to reassign or delete."""

    report = "open-items"


class NameMismatch(AuditError):
    """A staffer's staff file name is not its session's title, as after a /rename typed inside the session."""

    report = "names"
