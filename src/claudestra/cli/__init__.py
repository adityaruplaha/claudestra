"""claudestra's command line. Importing the command modules registers them on `app` and its groups, in this order,
which is the order `claudestra --help` and the menu list them in."""

# isort: off
from . import top, session, staff, tags, open_items, trash, machine, permissions, preferences, config  # noqa: F401
from . import setup, install  # noqa: F401
from .base import app

# isort: on

__all__ = ["app"]
