"""One role's chat model: ChatLiteLLM with every attempt counted, outages detected, keys refreshed, replies recorded or
replayed, tools and a response format never sent together, and parallel tool calls kept apart (plan, M2; D11).

ChatLiteLLM sends every request through ``completion_with_retry`` and ``acompletion_with_retry``, whole or streamed,
so those two are the seam. ChatLiteLLM's own retry is turned off (``max_retries=1`` makes one attempt), and so are the
retries litellm's OpenAI client makes by itself (``max_retries=0`` in each request, ``models.layer``); the attempts are
made here, so that each one is counted (``models.usage``) and an outage is told apart from other errors
(``models.outage``).

Two things ChatLiteLLM does are undone here. Before every request it writes its address and keys onto the litellm
module itself (``_client_params``), and litellm prefers that global address over the request's for Ollama, so one
role's request, with its key, could go to another role's server; here ``_client_params`` writes nothing global, and
the address and key go in each request. And it fills its provider key fields from the environment, where a ``repr``
would show them; here they are emptied, since the requests never use them (litellm reads the environment itself).

"Never send tools and ``format`` together" (S1a, answer 4): asked for both, qwen3.8 never called a tool and described
results it never fetched, in all 54 answers; S1a's advice is that the model layer refuse the combination. A request
with tools and a response format is refused before it is sent (``ToolsWithFormat``). Forced choices are meant to use
the response format, through ``with_structured_output(method="json_schema")``, since ``tool_choice`` reached Ollama
from neither client (S1a, answers 2 and 3; the plan's row "D9.8 qwen first"); the layer does not refuse a
``tool_choice``, which create_agent sends with its own structured output, so a caller must not rely on it with Ollama.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_litellm import ChatLiteLLM
from pydantic import ConfigDict, Field, SkipValidation, model_validator

from goldilocks_workbench.models.credentials import CredentialSource
from goldilocks_workbench.models.outage import ModelHealth, ModelOutage, RetryPolicy, is_auth_failure, is_outage
from goldilocks_workbench.models.recorded import (
    Mode,
    Recordings,
    StreamRecorder,
    chunks_from_reply,
    reply_from_response,
    response_from_reply,
)
from goldilocks_workbench.models.split import ToolCallSplitter
from goldilocks_workbench.models.usage import Attempt, Stopwatch, UsageMeter, token_counts


class ToolsWithFormat(ValueError):
    """A request offered tools and asked for a response format at once (S1a, answer 4)."""

    def __init__(self) -> None:
        super().__init__(
            "a model call either offers tools or asks for structured output, never both (spike S1a: the model then "
            "invents tool results)"
        )


class RoleChatModel(ChatLiteLLM):
    """ChatLiteLLM for one role, built by ``models.layer.ModelLayer``."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    role: str
    meter: SkipValidation[UsageMeter]
    health: SkipValidation[ModelHealth]
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    credential: SkipValidation[CredentialSource | None] = None
    recordings: SkipValidation[Recordings | None] = None
    max_retries: int = 1

    @model_validator(mode="after")
    def _no_keys_from_the_environment(self) -> RoleChatModel:
        for name in PROVIDER_KEY_FIELDS:
            object.__setattr__(self, name, None)
        return self

    @property
    def mode(self) -> Mode:
        return "live" if self.recordings is None else self.recordings.mode

    @property
    def _client_params(self) -> dict[str, Any]:
        """ChatLiteLLM's request parameters, without writing anything onto the litellm module."""
        params: dict[str, Any] = {
            **self._default_params,
            "model": self.model_name or self.model,
            "timeout": self.request_timeout,
            "api_base": self.api_base,
        }
        if self.extra_headers is not None:
            params["extra_headers"] = self.extra_headers
        return params

    def completion_with_retry(self, run_manager: CallbackManagerForLLMRun | None = None, **request: Any) -> Any:
        _refuse_tools_with_format(request)
        if self.recordings is not None and self.recordings.mode == "replay":
            return self._replay(request)
        attempt = 1
        refreshed = False
        while True:
            sent = self._with_key(request, refreshed)
            watch = Stopwatch()
            try:
                response = self.client.completion(**sent)
                if request.get("stream"):
                    # A stream may fail on its first chunk rather than on the call: that is still this attempt.
                    chunks = iter(response)
                    first = next(chunks, None)
            except Exception as error:
                attempt, refreshed = self._after_failure(error, attempt, refreshed, watch, wait=time.sleep)
                continue
            if request.get("stream"):
                return self._counted_stream(request, first, chunks, attempt, watch)
            return self._counted(request, response, attempt, watch)

    async def acompletion_with_retry(
        self, run_manager: AsyncCallbackManagerForLLMRun | None = None, **request: Any
    ) -> Any:
        _refuse_tools_with_format(request)
        if self.recordings is not None and self.recordings.mode == "replay":
            replayed = self._replay(request)
            return _aiter(replayed) if request.get("stream") else replayed
        attempt = 1
        refreshed = False
        while True:
            # A key's fetch may wait on the network: off the event loop.
            sent = request if self.credential is None else await asyncio.to_thread(self._with_key, request, refreshed)
            watch = Stopwatch()
            try:
                response = await self.client.acompletion(**sent)
                if request.get("stream"):
                    achunks = aiter(response)
                    first = await anext(achunks, None)
            except Exception as error:
                waits: list[float] = []
                attempt, refreshed = self._after_failure(error, attempt, refreshed, watch, wait=waits.append)
                for seconds in waits:
                    await asyncio.sleep(seconds)
                continue
            if request.get("stream"):
                return self._acounted_stream(request, first, achunks, attempt, watch)
            return self._counted(request, response, attempt, watch)

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        splitter = ToolCallSplitter()
        for chunk in super()._stream(messages, stop=stop, run_manager=run_manager, **kwargs):
            yield ChatGenerationChunk(message=splitter.split(chunk.message), generation_info=chunk.generation_info)

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        splitter = ToolCallSplitter()
        async for chunk in super()._astream(messages, stop=stop, run_manager=run_manager, **kwargs):
            yield ChatGenerationChunk(message=splitter.split(chunk.message), generation_info=chunk.generation_info)

    # One attempt's bookkeeping.

    def _with_key(self, request: dict[str, Any], refreshed: bool) -> dict[str, Any]:
        if self.credential is None:
            return request
        key = self.credential.refresh() if refreshed else self.credential.current()
        return {**request, "api_key": key}

    def _after_failure(
        self, error: Exception, attempt: int, refreshed: bool, watch: Stopwatch, *, wait: Any
    ) -> tuple[int, bool]:
        """Count the failed attempt; return the next attempt's number and whether to refresh the key, after waiting,
        or raise."""
        self._record(attempt, "error", watch, error=error)
        if is_auth_failure(error) and self.credential is not None and not refreshed:
            return attempt + 1, True
        if not is_outage(error):
            raise error
        if attempt >= self.retry.attempts:
            self.health.mark_down(self.role, self.model, type(error).__name__)
            raise ModelOutage(self.role, self.model, type(error).__name__) from error
        wait(self.retry.waits[attempt - 1])
        return attempt + 1, False

    def _counted(self, request: Mapping[str, Any], response: Any, attempt: int, watch: Stopwatch) -> Any:
        body = _as_dict(response)
        input_tokens, output_tokens = token_counts(_as_dict(body.get("usage")))
        self._record(attempt, "ok", watch, input_tokens=input_tokens, output_tokens=output_tokens)
        self.health.mark_up(self.role, self.model)
        if self.recordings is not None:
            self.recordings.keep(self.role, request, reply_from_response(body))
        return response

    def _counted_stream(
        self, request: Mapping[str, Any], first: Any, rest: Iterator[Any], attempt: int, watch: Stopwatch
    ) -> Iterator[dict[str, Any]]:
        recorder = StreamRecorder()
        ended = False
        try:
            if first is not None:
                body = _as_dict(first)
                recorder.add(body)
                yield body
            for chunk in rest:
                body = _as_dict(chunk)
                recorder.add(body)
                yield body
            ended = True
        except Exception as error:
            ended = True
            broken = self._broken_stream(error, attempt, watch)
            if broken is error:
                raise
            raise broken from error
        finally:
            if not ended:  # the caller stopped reading: the model answered, the count of tokens is unknown
                self._record(attempt, "ok", watch)
        self._end_stream(request, recorder, attempt, watch)

    async def _acounted_stream(
        self, request: Mapping[str, Any], first: Any, rest: AsyncIterator[Any], attempt: int, watch: Stopwatch
    ) -> AsyncIterator[dict[str, Any]]:
        recorder = StreamRecorder()
        ended = False
        try:
            if first is not None:
                body = _as_dict(first)
                recorder.add(body)
                yield body
            async for chunk in rest:
                body = _as_dict(chunk)
                recorder.add(body)
                yield body
            ended = True
        except Exception as error:
            ended = True
            broken = self._broken_stream(error, attempt, watch)
            if broken is error:
                raise
            raise broken from error
        finally:
            if not ended:
                self._record(attempt, "ok", watch)
        self._end_stream(request, recorder, attempt, watch)

    def _broken_stream(self, error: Exception, attempt: int, watch: Stopwatch) -> Exception:
        """A stream that failed after its first chunk cannot be sent again from here: an outage is raised as one,
        so that the run waits and resumes from its checkpoint (D33.4); any other error as it is."""
        self._record(attempt, "error", watch, error=error)
        if not is_outage(error):
            return error
        self.health.mark_down(self.role, self.model, type(error).__name__)
        return ModelOutage(self.role, self.model, type(error).__name__)

    def _end_stream(self, request: Mapping[str, Any], recorder: StreamRecorder, attempt: int, watch: Stopwatch) -> None:
        input_tokens, output_tokens = token_counts(recorder.usage)
        self._record(attempt, "ok", watch, input_tokens=input_tokens, output_tokens=output_tokens)
        self.health.mark_up(self.role, self.model)
        if self.recordings is not None:
            self.recordings.keep(self.role, request, recorder.reply())

    def _replay(self, request: Mapping[str, Any]) -> Any:
        assert self.recordings is not None
        watch = Stopwatch()
        reply = self.recordings.find(request)
        input_tokens, output_tokens = token_counts(reply.usage)
        self._record(1, "ok", watch, input_tokens=input_tokens, output_tokens=output_tokens)
        if request.get("stream"):
            return chunks_from_reply(reply, self.model)
        return response_from_reply(reply, self.model)

    def _record(
        self,
        attempt: int,
        outcome: Any,
        watch: Stopwatch,
        *,
        error: BaseException | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        self.meter.record(
            Attempt(
                role=self.role,
                model=self.model,
                attempt=attempt,
                outcome=outcome,
                seconds=watch.seconds(),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                error=None if error is None else type(error).__name__,
                mode=self.mode,
            )
        )


PROVIDER_KEY_FIELDS = (
    "openai_api_key",
    "azure_api_key",
    "anthropic_api_key",
    "replicate_api_key",
    "cohere_api_key",
    "openrouter_api_key",
)
"""ChatLiteLLM's key fields, which it fills from the environment and only its own ``_client_params`` reads."""


def _refuse_tools_with_format(request: Mapping[str, Any]) -> None:
    if request.get("tools") and (request.get("response_format") or request.get("format")):
        raise ToolsWithFormat()


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        dumped = dump()
        if isinstance(dumped, dict):
            return dumped
    return {}


async def _aiter(chunks: Iterator[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    for chunk in chunks:
        yield chunk
