# Carried from stfc/goldilocks-agent src/goldilocks_agent/graph.py@ea757c7 (_self_hosted_options, 22e6ee8), changed.
"""The options a self-hosted model is called with: thinking off and qwen3.8's non-thinking sampling (plan, M2; the
carry-over list's row "Self-hosted qwen options").

The predecessor's reasons, which still hold: the agent never shows the model's reasoning, so qwen3.8's default
thinking is only waiting (85% of generation time on the predecessor's shared VM, stfc/goldilocks-agent#76); on Ollama,
litellm turns a ``reasoning_effort`` outside low, medium and high into ``think: false``, and models that cannot think
accept it too; a vLLM server ignores it and turns thinking off for every request itself (its
``--default-chat-template-kwargs``), so vLLM gets the sampling only. qwen3.8 also needs its non-thinking sampling,
from its model card: Ollama's built-in temperature 1.0 and top_p 0.95 are its thinking-mode values.

Changes from the predecessor: ``top_p`` goes into ``model_kwargs`` too, since S1a found that ChatLiteLLM drops its own
``top_p`` field from the request (3 of 3), and the options are returned as ChatLiteLLM's fields and ``model_kwargs``
instead of litellm's keyword arguments (``changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md``, answer 1).
"""

from __future__ import annotations

from typing import Any, Final

QWEN_NON_THINKING_SAMPLING: Final = {"temperature": 0.7, "top_p": 0.8}
"""qwen3.8's non-thinking sampling, from its model card, as the predecessor set it."""


def self_hosted_options(model: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """ChatLiteLLM's fields and its ``model_kwargs`` for a model served by Ollama or vLLM: thinking off on Ollama, and
    qwen3.8's non-thinking sampling. A cloud model gets neither and keeps its provider's defaults."""
    fields: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    if model.startswith(("ollama_chat/", "ollama/")):
        extra["reasoning_effort"] = "none"
    elif not model.startswith("hosted_vllm/"):
        return fields, extra
    if "qwen3.8" in model.lower():
        fields["temperature"] = QWEN_NON_THINKING_SAMPLING["temperature"]
        fields["top_p"] = QWEN_NON_THINKING_SAMPLING["top_p"]
        extra["top_p"] = QWEN_NON_THINKING_SAMPLING["top_p"]
    return fields, extra
