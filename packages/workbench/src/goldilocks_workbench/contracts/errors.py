"""The error envelope in which every tool error reaches the model (plan, M1; D10).

A tool reports an error by raising ``ToolFailure`` or by returning an ``ErrorEnvelope``; the dispatch path turns
both, and its own refusals, into one message, ``{"error": {...}}``. Returned errors get the envelope too, which
ToolUniverse's lacks (design reference: ``src/tooluniverse/exceptions.py`` and ``base_rest_tool.py:232-236``
@7bd560b). The required fields are the four spike S1a measured (kind, retriable, problems, next_steps), with which
one rewrite fixed 60 of 60 broken calls (``changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md``). The
optional ``message`` is an addition S1a did not measure, for errors that are not about the arguments; an envelope
without one has exactly S1a's shape.
"""

from __future__ import annotations

from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

INVALID_ARGUMENTS: Final = "invalid_arguments"
GIVE_UP: Final = "Tell the user what happened; do not call this tool again with the same arguments."


class Problem(BaseModel):
    """One thing wrong with a call, named by the argument it concerns."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str = Field(description="The argument's path, such as 'grid' or 'smearing.kind'; empty for the call.")
    problem: str = Field(min_length=1)


class ErrorEnvelope(BaseModel):
    """What went wrong, whether calling again can help, and what to do next."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = Field(pattern=r"^[a-z][a-z0-9_]*$", description="A stable identifier, such as 'invalid_arguments'.")
    retriable: bool
    problems: tuple[Problem, ...] = ()
    next_steps: str = Field(min_length=1)
    message: str | None = Field(default=None, min_length=1)

    def to_message(self) -> dict[str, Any]:
        """The message the model gets; without a ``message``, exactly the shape S1a measured."""
        return {"error": self.model_dump(mode="json", exclude_none=True)}


class ToolFailure(Exception):
    """Raised by a tool to report an error in the envelope's terms."""

    def __init__(self, envelope: ErrorEnvelope) -> None:
        super().__init__(envelope.message or envelope.kind)
        self.envelope = envelope

    def __reduce__(self) -> tuple[type[ToolFailure], tuple[ErrorEnvelope]]:
        return (type(self), (self.envelope,))


def failure(kind: str, message: str) -> ErrorEnvelope:
    """An envelope for a failure that calling again cannot mend."""
    return ErrorEnvelope(kind=kind, retriable=False, message=message, next_steps=GIVE_UP)
