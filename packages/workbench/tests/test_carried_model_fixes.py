# Carried from stfc/goldilocks-agent tests/test_graph.py@ea757c7, with changes: re-targeted at the model layer.
"""The predecessor's tests of the fixes the model layer carries (plan, M2's proof: "carried fix tests pass under
middleware", here for the two fixes that run in the model layer; the carry-over list's rows "Self-hosted qwen options",
"Parallel tool-call split" and "Graph and server tests").

Changes from the predecessor: the qwen options are read from the request ChatLiteLLM sends, not from
``resolve_model``'s keyword arguments, and ``top_p`` is in ``model_kwargs`` too (S1a); the split's cases run through
the model layer's stream as LangChain chunks instead of through ``add_tool_call_delta`` on litellm's deltas.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from model_fakes import delta, reply, scripted

from goldilocks_workbench.models import LayerSettings, ModelLayer, ModelSettings, Role
from goldilocks_workbench.models.options import self_hosted_options


def request_for(model: str) -> dict[str, Any]:
    settings = LayerSettings(driver=ModelSettings(model=model))
    chat, fake = scripted(ModelLayer(settings), Role.DRIVER, reply("ok"))
    chat.invoke([HumanMessage("hi")])
    return fake.requests[0]


def test_qwen_answers_without_thinking_at_its_non_thinking_sampling() -> None:
    """qwen3.8's hidden thinking was most of the wait on the shared VM (2026-11-09); ``reasoning_effort="none"`` is
    litellm's way to send Ollama ``think: false``, and the model card's non-thinking sampling goes with it."""
    for model in ("ollama_chat/qwen3.8:27b", "ollama_chat/qwen3.8:latest"):
        request = request_for(model)
        assert request["reasoning_effort"] == "none"
        assert (request["temperature"], request["top_p"]) == (0.7, 0.8)


def test_other_ollama_models_answer_without_thinking_at_their_own_sampling() -> None:
    request = request_for("ollama_chat/ministral-3:3b")
    assert request["reasoning_effort"] == "none"
    assert request.get("temperature") is None
    assert "top_p" not in request


def test_qwen_on_vllm_keeps_its_sampling_and_asks_not_to_think() -> None:
    """vLLM ignores ``reasoning_effort``; changed from the predecessor, which left thinking to its server's flag, the
    request asks qwen's chat template not to think."""
    fields, extra = self_hosted_options("hosted_vllm/qwen3.8-27b")
    assert fields == {"temperature": 0.7, "top_p": 0.8}
    assert extra == {"top_p": 0.8, "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
    request = request_for("hosted_vllm/qwen3.8-27b")
    assert request["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert "reasoning_effort" not in request


def test_cloud_models_keep_their_own_reasoning_defaults() -> None:
    assert self_hosted_options("anthropic/claude-sonnet-5") == ({}, {})


def test_a_repeated_name_and_the_raw_calls_follow_the_split() -> None:
    """New here: a provider that repeats a call's name in each piece gives one name, not two joined; and the raw calls
    litellm leaves in ``additional_kwargs`` get the same indexes as the pieces."""
    from langchain_core.messages import AIMessageChunk

    from goldilocks_workbench.models.split import ToolCallSplitter

    splitter = ToolCallSplitter()
    first = AIMessageChunk(
        content="",
        tool_call_chunks=[{"name": "f", "args": '{"a": ', "id": "x", "index": 0}],
        additional_kwargs={"tool_calls": [{"index": 0, "id": "x", "function": {"name": "f", "arguments": '{"a": '}}]},
    )
    second = AIMessageChunk(content="", tool_call_chunks=[{"name": "f", "args": "1}", "id": None, "index": 0}])
    third = AIMessageChunk(
        content="",
        tool_call_chunks=[{"name": "g", "args": "{}", "id": "y", "index": 0}],
        additional_kwargs={"tool_calls": [{"index": 0, "id": "y", "function": {"name": "g", "arguments": "{}"}}]},
    )
    joined = splitter.split(first) + splitter.split(second) + splitter.split(third)
    assert isinstance(joined, AIMessageChunk)
    assert [(c["name"], c["args"]) for c in joined.tool_calls] == [("f", {"a": 1}), ("g", {})]
    assert [call["index"] for call in joined.additional_kwargs["tool_calls"]] == [0, 1]


@pytest.mark.parametrize(
    ("deltas", "expected"),
    [
        # OpenAI: the id and name first, the arguments in pieces after.
        (
            [delta(0, "a", "dft_set", '{"values": '), delta(0, None, None, "{}}")],
            [("a", "dft_set", {"values": {}})],
        ),
        # litellm's ollama_chat: parallel calls whole, all at index 0.
        (
            [
                delta(0, "a", "dft_settings", '{"group": "job"}'),
                delta(0, "b", "dft_settings", '{"group": "k_sampling"}'),
            ],
            [("a", "dft_settings", {"group": "job"}), ("b", "dft_settings", {"group": "k_sampling"})],
        ),
        # Parallel calls at their own indexes, interleaved.
        (
            [
                delta(0, "a", "dft_review", ""),
                delta(1, "b", "dft_settings", '{"gr'),
                delta(0, None, None, "{}"),
                delta(1, None, None, 'oup": "job"}'),
            ],
            [("a", "dft_review", {}), ("b", "dft_settings", {"group": "job"})],
        ),
        # New here: parallel calls at one index, each in pieces; a piece without an id continues the latest call,
        # where langchain-core alone would join it to the first.
        (
            [
                delta(0, "a", "dft_settings", '{"group": '),
                delta(0, None, None, '"job"}'),
                delta(0, "b", "dft_settings", '{"group": '),
                delta(0, None, None, '"k_sampling"}'),
            ],
            [("a", "dft_settings", {"group": "job"}), ("b", "dft_settings", {"group": "k_sampling"})],
        ),
    ],
)
def test_streamed_tool_calls_are_split_by_index_and_id(
    deltas: list[dict[str, Any]], expected: list[tuple[str, str, dict[str, Any]]]
) -> None:
    chat, _ = scripted(ModelLayer(), Role.DRIVER, deltas)
    chat.streaming = True
    message = chat.invoke([HumanMessage("hi")])
    assert [(c["id"], c["name"], c["args"]) for c in message.tool_calls] == expected
    assert message.invalid_tool_calls == []
