"""The typed frames the server streams to the page, and the card frames among them (plan, M2: "typed SSE frames plus
card frames"; D3: "The contract between server and frontend stays the same: the server pauses, the frontend shows a
card, and the user's answer resumes the run"; the carry-over list's row "SSE protocol and chat routes").

Every frame is a Pydantic model with a ``type`` that names it, sent as one server-sent event whose ``event`` is that
type and whose ``data`` is the frame's JSON; the TypeScript types are generated from these models (M4). The
predecessor's frames were untyped text deltas, ``tool_status``, ``tool_result``, ``dft_draft``, ``confirmation_needed``
and ``[DONE]``; here they become ``text``, ``tool_status``, ``card``, ``refused``, ``outage``, ``error`` and ``end``.
As in the predecessor, a tool's status shows its name only, never its arguments or result; the module cards that show
results come with their modules (M3, M4).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi.sse import ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

_FRAME = ConfigDict(extra="forbid", frozen=True)


class TextFrame(BaseModel):
    """A piece of the model's reply, as text: the page renders it as sanitised Markdown (D21.6)."""

    model_config = _FRAME
    type: Literal["text"] = "text"
    thread_id: str
    text: str


class ToolStatusFrame(BaseModel):
    """A tool call started or ended. Its name only (the predecessor's rule: one status line, never the arguments or
    the result in chat)."""

    model_config = _FRAME
    type: Literal["tool_status"] = "tool_status"
    thread_id: str
    call_id: str
    tool: str
    state: Literal["started", "succeeded", "failed"]


class PauseCard(BaseModel):
    """One pending pause: its ID, which is LangGraph's interrupt ID and stays the same across restarts (S4), its kind,
    its typed payload and the JSON Schema of the answer it takes."""

    model_config = _FRAME
    pause_id: str
    kind: str
    payload: dict[str, Any]
    answer_schema: dict[str, Any]


class CardFrame(BaseModel):
    """The run paused: every pending pause of the thread, gathered on one card frame."""

    model_config = _FRAME
    type: Literal["card"] = "card"
    thread_id: str
    pauses: tuple[PauseCard, ...]


class RefusedFrame(BaseModel):
    """An answer or a turn was refused before anything ran: a pause ID that is not pending, an answer that does not fit
    its pause, a pause no kind knows, or text typed at a pause that cannot be rejected. The pauses stay as they were."""

    model_config = _FRAME
    type: Literal["refused"] = "refused"
    thread_id: str
    reason: Literal["not_pending", "invalid_answer", "untyped_pause", "cannot_reject"]
    problems: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()


class OutageFrame(BaseModel):
    """The outage card (D33.4): a model is not answering, the run waits and resumes from its checkpoint by itself when
    the model is back; or the model is back."""

    model_config = _FRAME
    type: Literal["outage"] = "outage"
    thread_id: str | None = None
    role: str
    model: str
    state: Literal["down", "up"]
    since: datetime
    reason: str | None = None


class ErrorFrame(BaseModel):
    """The turn failed with an error that is not an outage; its kind, never a message that may quote the request."""

    model_config = _FRAME
    type: Literal["error"] = "error"
    thread_id: str
    kind: str


class EndFrame(BaseModel):
    """The stream's last frame: the run finished, paused at a card, waits for a model, or failed."""

    model_config = _FRAME
    type: Literal["end"] = "end"
    thread_id: str
    status: Literal["finished", "paused", "waiting_for_model", "failed", "refused"]


Frame = Annotated[
    TextFrame | ToolStatusFrame | CardFrame | RefusedFrame | OutageFrame | ErrorFrame | EndFrame,
    Field(discriminator="type"),
]
FRAMES: TypeAdapter[Frame] = TypeAdapter(Frame)


def to_event(frame: BaseModel) -> ServerSentEvent:
    """The frame, or any typed event, as one server-sent event named by its ``type``."""
    data = frame.model_dump(mode="json")
    return ServerSentEvent(event=str(data["type"]), data=data)
