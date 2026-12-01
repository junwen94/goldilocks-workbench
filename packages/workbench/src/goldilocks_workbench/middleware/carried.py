# Carried from stfc/goldilocks-agent src/goldilocks_agent/graph.py@ea757c7 (edcb5ee, 5a037d8), changed.
"""Two of the predecessor's fixes as agent middleware (plan, M2: "the carried fixes as middleware (orphan repair,
single system message, parallel-call split)"; D3, whose list of what the hand-built graph's behaviour moves to names
LangChain's built-in middleware; the carry-over list's rows "Single system message" and "Orphaned tool-call repair").

The order in an agent's middleware list: ``[..., SingleSystemMessage(), RepairOrphanedToolCalls()]``, after any
middleware that changes the messages. create_agent runs the first middleware outermost, so the last sees the request
the model gets; the repair goes last, so that it sees the messages after the system messages have been taken out of
them, and a system message between a model message and its tool answers does not hide an answer.

**One system message, first** (edcb5ee). Some chat templates, such as the Hugging Face templates a vLLM server uses,
refuse a system message that is not the first, so every system message of a model call is joined, in order, into the
first. The predecessor built its one message from the profile's prompt, the experience level's pitch and the
wrap-up note; here those come from the form's profile and from other middleware (the light agent's wrap-up note, ada
plan A1), and this middleware joins whatever system messages reach the model.

**Orphaned tool calls answered** (5a037d8). A model message with tool calls whose answers never landed, as when a run
paused at a card and a new message arrived instead of the answer, is refused by every provider, and once
checkpointed it fails the thread on every later call. Each call left without an answer gets an error answer right
after the answers that did land. As in the predecessor, the repair is made on the messages of each model call and
never written back to the state, so it costs little to redo and it heals threads that were already broken. It is also
prevented at the source: the server answers a pending card with a rejection when the user types instead
(``pauses.protocol``; the plan's "text typed at a pending card counts as a rejection with feedback"). A tool call with
no ID gets an answer with the ID "", where the predecessor's repair stopped with a ``KeyError``.

The third carried fix, the parallel-call split, is in the model layer (``models.split``): the pieces of a streamed
reply are joined inside the chat model, before any middleware sees the message.

Changes from the predecessor: LangChain middleware on LangChain messages instead of functions on litellm's message
dicts, and the error answer is the dispatch path's envelope (``contracts.failure``), as every tool error is.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Final

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage

from goldilocks_workbench.contracts.errors import failure
from goldilocks_workbench.validation.caps import envelope_content

Handler = Callable[[ModelRequest[Any]], ModelResponse[Any]]
AsyncHandler = Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]

INTERRUPTED: Final = (
    "This tool call was interrupted before it completed (for example, a pending confirmation was never answered) and "
    "its result was lost."
)


class SingleSystemMessage(AgentMiddleware[Any, Any, Any]):
    """Joins every system message of a model call into one, first. It goes after any middleware that adds messages,
    and before ``RepairOrphanedToolCalls`` (the module's docstring)."""

    def wrap_model_call(self, request: ModelRequest[Any], handler: Handler) -> ModelResponse[Any]:
        return handler(single_system_message(request))

    async def awrap_model_call(self, request: ModelRequest[Any], handler: AsyncHandler) -> ModelResponse[Any]:
        return await handler(single_system_message(request))


class RepairOrphanedToolCalls(AgentMiddleware[Any, Any, Any]):
    """Answers, for the model call only, each tool call whose answer never landed. It goes last (the module's
    docstring)."""

    def wrap_model_call(self, request: ModelRequest[Any], handler: Handler) -> ModelResponse[Any]:
        return handler(request.override(messages=repair_orphaned_tool_calls(request.messages)))

    async def awrap_model_call(self, request: ModelRequest[Any], handler: AsyncHandler) -> ModelResponse[Any]:
        return await handler(request.override(messages=repair_orphaned_tool_calls(request.messages)))


def single_system_message(request: ModelRequest[Any]) -> ModelRequest[Any]:
    """The request with its system message and any system messages among its messages joined into one, in order. Text
    contents are joined as text; if any is a list of content blocks, the blocks are kept, in order, with a text block
    between messages, so that no block, and no provider field such as a cache marker, is lost."""
    inline = [message for message in request.messages if isinstance(message, SystemMessage)]
    if not inline:
        return request
    systems = ([request.system_message] if request.system_message else []) + inline
    contents = [message.content for message in systems if message.content]
    joined: SystemMessage
    if all(isinstance(content, str) for content in contents):
        joined = SystemMessage("\n\n".join(str(content) for content in contents))
    else:
        blocks: list[str | dict[Any, Any]] = []
        for content in contents:
            if blocks:
                blocks.append({"type": "text", "text": "\n\n"})
            blocks.extend([{"type": "text", "text": content}] if isinstance(content, str) else content)
        joined = SystemMessage(content=blocks)
    others: list[AnyMessage] = [message for message in request.messages if not isinstance(message, SystemMessage)]
    return request.override(system_message=joined, messages=others)


def repair_orphaned_tool_calls(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """The messages with an error answer after each model message's tool calls that have none among the tool
    messages right after it; well-formed history comes back unchanged."""
    repaired: list[AnyMessage] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        repaired.append(message)
        index += 1
        if not isinstance(message, AIMessage) or not message.tool_calls:
            continue
        answered: set[str] = set()
        while index < len(messages) and isinstance(messages[index], ToolMessage):
            answer = messages[index]
            assert isinstance(answer, ToolMessage)
            repaired.append(answer)
            answered.add(answer.tool_call_id)
            index += 1
        for call in message.tool_calls:
            call_id = call.get("id") or ""
            if call_id in answered:
                continue
            repaired.append(
                ToolMessage(
                    content=envelope_content(failure("interrupted", INTERRUPTED)),
                    tool_call_id=call_id,
                    name=call.get("name"),
                    status="error",
                )
            )
    return repaired
