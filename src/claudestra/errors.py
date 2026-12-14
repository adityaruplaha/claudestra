"""The exceptions claudestra raises for what it will not do. Every layer imports them from here, and this module
imports nothing from the package."""

from __future__ import annotations


class Refused(Exception):
    """An action this caller may not take, or that would be unsafe."""


class Unchanged(Refused):
    """A change that is in place already, so there is nothing to do: reported as such, not as a failure. A
    refusal still, so that whatever catches refusals stops before it acts."""


class NeedsDescription(Refused):
    """A hire with nothing that says what the staffer works on, which a caller at a terminal may ask for."""


class NoMatch(Refused):
    """A name or an ID that finds no one session, or no staffer: nothing was asked that could be refused, so it is
    reported as what was not found."""
