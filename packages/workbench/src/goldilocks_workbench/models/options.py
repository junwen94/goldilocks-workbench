# Carried from stfc/goldilocks-agent src/goldilocks_agent/graph.py@ea757c7 (_self_hosted_options, 22e6ee8), changed.
"""The options a self-hosted model is called with: thinking off and qwen3.8's non-thinking sampling (plan, M2; the
carry-over list's row "Self-hosted qwen options").

The predecessor's reasons, which still hold: the agent never shows the model's reasoning, so qwen3.8's default
thinking is only waiting (85% of generation time on the predecessor's shared VM, stfc/goldilocks-agent#76); on Ollama,
litellm turns a ``reasoning_effort`` outside low, medium and high into ``think: false``, and models that cannot think
accept it too. qwen3.8 also needs its non-thinking sampling, from its model card: Ollama's built-in temperature 1.0
and top_p 0.95 are its thinking-mode values.

Changes from the predecessor:
- ``top_p`` goes into ``model_kwargs`` too, since S1a found that ChatLiteLLM drops its own ``top_p`` field from the
  request (3 of 3), and the options are returned as ChatLiteLLM's fields and ``model_kwargs`` instead of litellm's
  keyword arguments (``changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md``, answer 1).
- qwen3.8 on a vLLM server is asked not to think with ``chat_template_kwargs: {"enable_thinking": false}``, vLLM's
  per-request way to pass it to qwen's chat template. vLLM ignores ``reasoning_effort``, and the predecessor relied
  on its shared server's ``--default-chat-template-kwargs`` flag instead, which a user's own server may not have.
  Not tested against a vLLM server here; the request is.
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
    vllm = model.startswith("hosted_vllm/")
    if model.startswith(("ollama_chat/", "ollama/")):
        extra["reasoning_effort"] = "none"
    elif not vllm:
        return fields, extra
    if "qwen3.8" in model.lower():
        fields["temperature"] = QWEN_NON_THINKING_SAMPLING["temperature"]
        fields["top_p"] = QWEN_NON_THINKING_SAMPLING["top_p"]
        extra["top_p"] = QWEN_NON_THINKING_SAMPLING["top_p"]
        if vllm:
            extra["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
    return fields, extra
