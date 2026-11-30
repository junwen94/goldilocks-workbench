"""The model layer: one chat model per role, sharing one meter, one health record and one set of recordings (D11: "All
forms reach models through one configurable layer: LangChain chat models, with litellm underneath through
`langchain-litellm`"; plan, M2).

``ModelLayer.model(role)`` gives the role's ``RoleChatModel``, built from its settings with the self-hosted options
(``models.options``), the explicit ``num_ctx`` and reply size (``models.settings``), and the layer's meter, health,
retry policy, key and recordings. ``probe`` asks whether a role's model answers again after an outage, for the
server's resume (D33.4): an Ollama server is asked its version, which is not a model call; any other model is sent a
one-token request, one attempt with a timeout of ``PROBE_TIMEOUT_S``, which is a model call and is counted. Either way
the probe marks no model up, so it tells no listener anything, and keeps no recording: only the resumed run's own call
marks the model up, if it succeeds.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

import httpx

from goldilocks_workbench.models.chat import RoleChatModel
from goldilocks_workbench.models.credentials import CredentialSource
from goldilocks_workbench.models.options import self_hosted_options
from goldilocks_workbench.models.outage import ModelHealth, RetryPolicy
from goldilocks_workbench.models.recorded import Recordings
from goldilocks_workbench.models.settings import LayerSettings, ModelSettings, Role
from goldilocks_workbench.models.usage import UsageMeter

PROBE_TIMEOUT_S: Final = 5.0


class ModelLayer:
    """Builds and keeps one chat model per role."""

    def __init__(
        self,
        settings: LayerSettings | None = None,
        *,
        meter: UsageMeter | None = None,
        health: ModelHealth | None = None,
        retry: RetryPolicy | None = None,
        credentials: Mapping[Role, CredentialSource] | None = None,
        recordings: Recordings | None = None,
    ) -> None:
        self.settings = settings or LayerSettings()
        self.meter = meter or UsageMeter()
        self.health = health or ModelHealth()
        self.retry = retry or RetryPolicy()
        self.recordings = recordings
        self._credentials = dict(credentials or {})
        self._models: dict[Role, RoleChatModel] = {}

    def model(self, role: Role) -> RoleChatModel:
        if role not in self._models:
            self._models[role] = self._build(role, self.settings.for_role(role))
        return self._models[role]

    def probe(self, role: Role) -> bool:
        """Whether the role's model answers now; never raises."""
        settings = self.settings.for_role(role)
        if self.recordings is not None and self.recordings.mode == "replay":
            return True
        try:
            if settings.ollama and settings.base:
                response = httpx.get(f"{settings.base.rstrip('/')}/api/version", timeout=PROBE_TIMEOUT_S)
                return response.status_code == 200
            # One attempt, with the probe's timeout: the role's retries and its long timeout would hold the waiter. A
            # health record of its own, since the layer's would mark the model up and announce it; no recordings, since
            # the ping is no reply worth keeping.
            quick = self.model(role).model_copy(
                update={
                    "retry": RetryPolicy(waits=()),
                    "request_timeout": PROBE_TIMEOUT_S,
                    "health": ModelHealth(),
                    "recordings": None,
                }
            )
            quick.bind(max_tokens=1).invoke("ping")
        except Exception:
            return False
        return True

    def _build(self, role: Role, settings: ModelSettings) -> RoleChatModel:
        fields, extra = self_hosted_options(settings.model) if settings.self_hosted else ({}, {})
        options: dict[str, Any] = {
            "model": settings.model,
            "api_base": settings.base,
            # num_ctx is Ollama's; a cloud provider would refuse it.
            "num_ctx": settings.num_ctx if settings.self_hosted else None,
            "max_tokens": settings.max_tokens,
            "request_timeout": settings.timeout_s,
            "streaming": settings.stream,
            # ChatLiteLLM asks for a streamed reply's usage from OpenAI only; Ollama reports it too when asked.
            "stream_options": {"include_usage": True},
            # No retries inside litellm's own clients: every attempt is made, and counted, by the model layer.
            "model_kwargs": {"max_retries": 0, **extra},
            **fields,
        }
        return RoleChatModel(
            role=role.value,
            meter=self.meter,
            health=self.health,
            retry=self.retry,
            credential=self._credentials.get(role),
            recordings=self.recordings,
            **options,
        )
