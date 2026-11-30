"""What each role's model is and how it is called (plan, M2: "ChatLiteLLM with roles (driver, router, planner; all
qwen3.8 27B by default), explicit `num_ctx`, thinking off"; D11).

A role is a part of the agent that calls a model: the driver holds the conversation, the router makes the forced
choices of D9.8 and D27, the planner writes plans (D9). Each role has its own settings, so that a user with an API key
can give one role a cloud model (D11), and its own counters (``models.usage``).

The defaults are D11's target, qwen3.8 27B on a local Ollama, with the context and reply sizes of ``budgets.toml``:
``num_ctx`` is the context Ollama allocates, sent explicitly as the plan asks (S1a found Ollama's own default held a
12,339-token prompt on the owner's Mac and called that no reason to leave it out), and ``max_tokens`` is the reply
reserve (spikes S1a and S1b, ``changes/2026-11-25-workbench/spikes/``). Sampling and thinking-off come from
``models.options``, by the model's name.

The driver streams its replies, so that the chat shows text as it comes, as the predecessor's did; the router and the
planner do not, since their replies are read whole. A streamed reply's tool calls are kept apart by the carried split
(``models.split``).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, model_validator

from goldilocks_workbench.budgets import load_budgets

DEFAULT_MODEL: Final = "ollama_chat/qwen3.8:27b"
"""D11: qwen3.8 27B through Ollama, the tag the shared instance serves (D11's facts). S1a ran ``qwen3.8:latest``,
which Ollama resolves to the same 27B Q4_K_M build."""

OLLAMA_BASE: Final = "http://127.0.0.1:11434"
"""Ollama's default address on the user's machine (D21.4)."""


class Role(StrEnum):
    """The parts of the agent that call a model (plan, M2)."""

    DRIVER = "driver"
    ROUTER = "router"
    PLANNER = "planner"


class ModelSettings(BaseModel):
    """One role's model: a litellm model name, where it is served, and the sizes it is called with."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str = Field(default=DEFAULT_MODEL, min_length=1)
    """A litellm model name: ``ollama_chat/<tag>`` for Ollama, ``hosted_vllm/<name>`` for a vLLM server, or a cloud
    provider's name such as ``anthropic/<model>``."""
    api_base: str | None = Field(default=None, pattern=r"^https?://")
    """The server's address, ``http://`` or ``https://`` and the rest; ``None`` for Ollama's default address with an
    Ollama model, and for a cloud provider, whose address litellm knows. An address without its scheme is refused here,
    since every request to it would fail."""
    num_ctx: PositiveInt = Field(default_factory=lambda: load_budgets().context.num_ctx)
    max_tokens: PositiveInt = Field(default_factory=lambda: load_budgets().context.reply_reserve)
    timeout_s: PositiveFloat = 600.0
    """How long one attempt may take before it counts as failed. The predecessor's shared VM took 64 s for a reply at
    the 95th percentile with thinking on (stfc/goldilocks-agent#76); ten minutes leaves room for a cold model load on
    a laptop."""
    stream: bool = False
    """Whether the replies are streamed (the driver's are, by default)."""

    @model_validator(mode="after")
    def _reply_fits(self) -> Self:
        if self.max_tokens >= self.num_ctx:
            raise ValueError(f"max_tokens ({self.max_tokens}) must leave room in num_ctx ({self.num_ctx})")
        return self

    @property
    def ollama(self) -> bool:
        return self.model.startswith(("ollama_chat/", "ollama/"))

    @property
    def base(self) -> str | None:
        """The address the requests go to."""
        return self.api_base or (OLLAMA_BASE if self.ollama else None)

    @property
    def self_hosted(self) -> bool:
        """Served by Ollama or vLLM, which take the self-hosted options (``models.options``)."""
        return self.model.startswith(("ollama_chat/", "ollama/", "hosted_vllm/"))


class LayerSettings(BaseModel):
    """Every role's settings. All three default to the same model (plan, M2)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    driver: ModelSettings = Field(default_factory=lambda: ModelSettings(stream=True))
    router: ModelSettings = Field(default_factory=lambda: ModelSettings())
    planner: ModelSettings = Field(default_factory=lambda: ModelSettings())

    def for_role(self, role: Role) -> ModelSettings:
        settings: ModelSettings = getattr(self, role.value)
        return settings
