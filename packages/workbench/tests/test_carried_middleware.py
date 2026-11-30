# Carried from stfc/goldilocks-agent tests/test_graph.py@ea757c7, changed: re-targeted at middleware.
"""The predecessor's tests of the orphaned-call repair, under middleware (plan, M2: "carried fix tests pass under
middleware"; the carry-over list's row "Graph and server tests"), and new tests of the single system message, which the
predecessor tested only for its experience-level text.

Changes from the predecessor: the repair runs on LangChain messages and answers with the dispatch path's envelope;
the incident's end-to-end test, which needed a cloud key, runs offline here on create_agent with a scripted model.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import interrupt

from goldilocks_workbench.middleware import RepairOrphanedToolCalls, SingleSystemMessage, repair_orphaned_tool_calls


def call(call_id: str, name: str) -> dict[str, Any]:
    return {"id": call_id, "name": name, "args": {}, "type": "tool_call"}


def test_repair_orphaned_tool_calls_fills_in_missing_tool_results() -> None:
    """2026-09-16 incident: a user typing a new message instead of answering a pending confirmation card leaves a
    model message's tool calls unanswered in the checkpointer, which every provider then refuses."""
    messages: list[AnyMessage] = [
        HumanMessage("hi"),
        AIMessage("", tool_calls=[call("call_1", "a"), call("call_2", "b")]),
        HumanMessage("a new message sent before either call resolved"),
    ]
    repaired = repair_orphaned_tool_calls(messages)
    assert repaired[0] is messages[0]
    assert repaired[1] is messages[1]
    for position, call_id, name in ((2, "call_1", "a"), (3, "call_2", "b")):
        answer = repaired[position]
        assert isinstance(answer, ToolMessage)
        assert (answer.tool_call_id, answer.name, answer.status) == (call_id, name, "error")
        error = json.loads(str(answer.content))["error"]
        assert error["kind"] == "interrupted"
        assert "interrupted" in error["message"]
    assert repaired[4] is messages[2]


def test_repair_orphaned_tool_calls_leaves_well_formed_history_untouched() -> None:
    messages: list[AnyMessage] = [
        HumanMessage("hi"),
        AIMessage("", tool_calls=[call("call_1", "a")]),
        ToolMessage("{}", tool_call_id="call_1"),
        AIMessage("done"),
    ]
    assert repair_orphaned_tool_calls(messages) == messages


def test_repair_orphaned_tool_calls_only_backfills_the_id_that_never_landed() -> None:
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[call("call_1", "a"), call("call_2", "b")]),
        ToolMessage("{}", tool_call_id="call_1"),
        HumanMessage("next turn"),
    ]
    repaired = repair_orphaned_tool_calls(messages)
    assert repaired[1] is messages[1]
    assert isinstance(repaired[2], ToolMessage) and repaired[2].tool_call_id == "call_2"
    assert repaired[3] is messages[2]


class Scripted(BaseChatModel):
    """Calls ``confirm`` on the first turn and answers in words afterwards; keeps every request it is sent."""

    seen: list[list[BaseMessage]]

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Runnable[LanguageModelInput, AIMessage]:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.seen.append(list(messages))
        humans = [m for m in messages if isinstance(m, HumanMessage)]
        if len(humans) == 1 and not any(isinstance(m, ToolMessage) for m in messages):
            reply = AIMessage("", tool_calls=[call("call-confirm", "confirm")])
        else:
            reply = AIMessage(f"answered after {len(humans)} messages")
        return ChatResult(generations=[ChatGeneration(message=reply)])


@tool
def confirm() -> str:
    """Asks the user to confirm."""
    return str(interrupt({"kind": "confirm"}))


def test_new_message_while_tool_interrupt_pending_self_heals_instead_of_crashing() -> None:
    """The incident end to end, offline: a tool call left paused, then a new message instead of the answer. Without
    the repair the history the model gets has a tool call with no answer; with it, every call is answered."""
    model = Scripted(seen=[])
    agent = create_agent(model, [confirm], middleware=[RepairOrphanedToolCalls()], checkpointer=InMemorySaver())
    config: Any = {"configurable": {"thread_id": "typed-ahead"}}
    agent.invoke({"messages": [HumanMessage("please confirm")]}, config)
    assert agent.get_state(config).interrupts, "expected the run to pause at the confirmation"

    result = agent.invoke({"messages": [HumanMessage("never mind, what is the density of NaCl?")]}, config)
    assert str(result["messages"][-1].content).startswith("answered after 2")
    sent = model.seen[-1]
    asked = next(m for m in sent if isinstance(m, AIMessage) and m.tool_calls)
    answer = sent[sent.index(asked) + 1]
    assert isinstance(answer, ToolMessage) and answer.tool_call_id == "call-confirm"
    # The repair is for the model call only: the checkpointed state is not rewritten.
    state = agent.get_state(config).values["messages"]
    assert not any(isinstance(m, ToolMessage) and m.tool_call_id == "call-confirm" for m in state)

    again = agent.invoke({"messages": [HumanMessage("and its melting point?")]}, config)
    assert str(again["messages"][-1].content).startswith("answered after 3")


class AddsSystemMessage(AgentMiddleware[Any, Any, Any]):
    """Puts a second system message among the messages, as a wrap-up note might."""

    def wrap_model_call(self, request: ModelRequest[Any], handler: Any) -> ModelResponse[Any]:
        note = SystemMessage("This turn has used its tool calls: reply now.")
        return handler(request.override(messages=[*request.messages, note]))  # type: ignore[no-any-return]


def test_the_model_gets_one_system_message_first() -> None:
    """edcb5ee: some chat templates refuse a system message that is not the first."""
    model = Scripted(seen=[])
    agent = create_agent(
        model,
        [],
        system_prompt="You are Goldilocks.",
        # Last, so innermost: create_agent runs the first middleware outermost, and this one must see every change.
        middleware=[AddsSystemMessage(), SingleSystemMessage()],
    )
    agent.invoke({"messages": [HumanMessage("hi"), AIMessage("hello"), HumanMessage("and now?")]})
    sent = model.seen[-1]
    systems = [m for m in sent if isinstance(m, SystemMessage)]
    assert len(systems) == 1
    assert sent[0] is systems[0]
    assert sent[0].content == "You are Goldilocks.\n\nThis turn has used its tool calls: reply now."


def test_content_blocks_are_kept_when_system_messages_are_joined() -> None:
    model = Scripted(seen=[])
    cached = SystemMessage(content=[{"type": "text", "text": "Skills: ...", "cache_control": {"type": "ephemeral"}}])

    class AddsBlocks(AgentMiddleware[Any, Any, Any]):
        def wrap_model_call(self, request: ModelRequest[Any], handler: Any) -> ModelResponse[Any]:
            return handler(request.override(messages=[*request.messages, cached]))  # type: ignore[no-any-return]

    agent = create_agent(
        model, [], system_prompt="You are Goldilocks.", middleware=[AddsBlocks(), SingleSystemMessage()]
    )
    agent.invoke({"messages": [HumanMessage("hi")]})
    sent = model.seen[-1][0]
    assert isinstance(sent, SystemMessage)
    assert sent.content == [
        {"type": "text", "text": "You are Goldilocks."},
        {"type": "text", "text": "\n\n"},
        {"type": "text", "text": "Skills: ...", "cache_control": {"type": "ephemeral"}},
    ]


def test_in_the_documented_order_a_system_message_among_the_answers_hides_none() -> None:
    """``[..., SingleSystemMessage(), RepairOrphanedToolCalls()]``: the repair sees the messages after the system
    messages are taken out, so an answer after a stray system message still counts and is not answered twice."""
    model = Scripted(seen=[])

    class InsertsSystemMessage(AgentMiddleware[Any, Any, Any]):
        def wrap_model_call(self, request: ModelRequest[Any], handler: Any) -> ModelResponse[Any]:
            messages = list(request.messages)
            position = next(i for i, m in enumerate(messages) if isinstance(m, ToolMessage))
            messages.insert(position, SystemMessage("a note"))
            return handler(request.override(messages=messages))  # type: ignore[no-any-return]

    agent = create_agent(
        model, [], middleware=[InsertsSystemMessage(), SingleSystemMessage(), RepairOrphanedToolCalls()]
    )
    agent.invoke(
        {
            "messages": [
                HumanMessage("hi"),
                AIMessage("", tool_calls=[call("c1", "a")]),
                ToolMessage('{"result": 1}', tool_call_id="c1"),
                HumanMessage("and?"),
            ]
        }
    )
    sent = model.seen[-1]
    assert [m.tool_call_id for m in sent if isinstance(m, ToolMessage)] == ["c1"]
    assert sum(isinstance(m, SystemMessage) for m in sent) == 1


def test_a_model_call_with_one_system_message_is_left_as_it_is() -> None:
    model = Scripted(seen=[])
    agent = create_agent(model, [], system_prompt="You are Goldilocks.", middleware=[SingleSystemMessage()])
    agent.invoke({"messages": [HumanMessage("hi"), AIMessage("hello"), HumanMessage("again")]})
    sent = model.seen[-1]
    assert [type(m).__name__ for m in sent] == ["SystemMessage", "HumanMessage", "AIMessage", "HumanMessage"]
