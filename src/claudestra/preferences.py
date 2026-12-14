"""What the user's preferences are (docs/architecture.md §6.6): each one's question, the values it takes and what
each means, and preferences.yaml as a pydantic model built from them. config.py declares the file, and
ops/preferences.py reads and writes it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, create_model

from .schema import Sparse


@dataclass(frozen=True)
class Choice:
    """A preference answered by one of a few words, each with what it means."""

    question: str
    choices: dict[str, str]  # value -> what it means, for the question and for sessions reading it
    unset: str = "ask the user"  # what holds until the user chooses

    @property
    def annotation(self) -> Any:
        return Literal[tuple(self.choices)]

    def means(self, value) -> str:
        return self.choices[value] if value is not None else f"not chosen, so {self.unset}"

    @property
    def takes(self) -> str:
        return f"is one of {', '.join(self.choices)}"


@dataclass(frozen=True)
class Text:
    """A preference answered in the user's own words, which sessions read as the user's."""

    question: str
    max_length: int = 500
    multiline: bool = False
    unset: str = "nothing"

    @property
    def annotation(self) -> Any:
        return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=self.max_length)]

    def means(self, value) -> str:
        return value if value is not None else f"not chosen, so {self.unset}"

    @property
    def takes(self) -> str:
        return f"is {'' if self.multiline else 'one line of '}text, up to {self.max_length} characters"


Preference = Choice | Text

PREFERENCES: dict[str, Preference] = {
    "finished-transcripts": Choice(
        "Once a session's work has gone out (a report handed in, a change merged), what happens to its conversation?",
        {
            "ask": "ask the user whether to keep it",
            "keep": "keep it; propose removing a session only when the user asks",
            "disposable": "it has served its purpose: offer to trash it without raising the loss of its history",
        },
    ),
    "fan-out-model": Choice(
        "When a session runs many subagents on one job, which model do they use?",
        {
            "ask": "project the usage and ask the user before launching anything large",
            "same": "the session's own model, whatever the size",
            "cheaper": "a cheaper model for a heavy fan-out, the session's own for a light one; "
            "say the projection and the choice before launching anything large",
        },
    ),
    "device-scopes-machine-bound": Choice(
        "Is a device-scope session bound to its own machine?",
        {
            "yes": "never move it to another machine, or give it a folder on one; claudestra refuses",
            "no": "allow it, with a warning",
        },
        unset="yes",
    ),
    "update-reminders": Choice(
        "Should claudestra remind you, at your terminal, when a newer release is out?",
        {"yes": "check at most once a day, and say so when a newer release is out", "no": "never check"},
        unset="yes",
    ),
    "when-away": Choice(
        "While you are away, what does a session do when it meets a decision that is yours?",
        {
            "wait": "stop and wait for the user",
            "continue": "hold only what depends on the user, write the decision down where the user will look, and "
            "carry on with the rest; contain anything that goes wrong with steps that can be undone",
        },
    ),
    "state-files": Text(
        "Who keeps a state file besides the open items, to carry what matters past a context window: in what form, "
        "where, and how each is named?",
        max_length=1000,
        unset="no one; a manager's open items are its record",
    ),
    "compact-when": Choice(
        "Is a running staffer compacted when it is stopped, after the turn in which it brings its records up to date?",
        {
            "when-asked": "only when the stop asks for it, with `session stop --compact`",
            "every-stop": "at every stop, so that its next start resumes from a small context",
        },
        unset="compact only when the stop asks for it, with `--compact`",
    ),
    "rotate-when": Choice(
        "When does a manager give a staffer a new session (`claudestra staff rotate`) rather than resume its old one? "
        "claudestra never rotates a staffer on its own.",
        {
            "task-done": "once its task is done and its records hold everything a successor needs, stop it, then "
            "rotate it; to bring it back after a long time inactive, rotate it, then start it",
            "when-told": "only when the user says so",
            "ask": "ask the user each time",
        },
    ),
    "lifecycle": Text(
        "Anything else about when staffers are stopped, compacted or rotated, in your own words?",
        max_length=2000,
        multiline=True,
        unset="nothing beyond compact-when and rotate-when",
    ),
}


def _model() -> type[BaseModel]:
    """preferences.yaml as a pydantic model: each preference's value, or None where it is not chosen, which is
    not written."""

    class Chosen(Sparse):
        model_config = ConfigDict(extra="forbid", frozen=True)

    fields: dict = {
        key.replace("-", "_"): (pref.annotation | None, Field(None, alias=key)) for key, pref in PREFERENCES.items()
    }
    return create_model("Preferences", __base__=Chosen, **fields)


MODEL = _model()
