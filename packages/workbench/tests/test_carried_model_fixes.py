# Carried from stfc/goldilocks-agent tests/test_graph.py@ea757c7, with changes: re-targeted at the model layer.
"""The predecessor's tests of the fixes the model layer carries (plan, M2: "carried fix tests pass under middleware";
the carry-over list's rows "Self-hosted qwen options", "Parallel tool-call split" and "Graph and server tests").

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


def test_qwen_on_vllm_keeps_its_sampling_and_leaves_thinking_to_the_server() -> None:
    """vLLM ignores ``reasoning_effort``; its server turns thinking off for every request."""
    fields, extra = self_hosted_options("hosted_vllm/qwen3.8-27b")
    assert fields == {"temperature": 0.7, "top_p": 0.8}
    assert extra == {"top_p": 0.8}


def test_cloud_models_keep_their_own_reasoning_defaults() -> None:
    assert self_hosted_options("anthropic/claude-sonnet-5") == ({}, {})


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
