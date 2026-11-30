"""A stand-in for the litellm module that ChatLiteLLM calls, for the model layer's tests: it answers from a script and
keeps every request it was sent."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any

from litellm.exceptions import APIConnectionError, AuthenticationError, BadRequestError

from goldilocks_workbench.models import ModelLayer, Role, RoleChatModel
from goldilocks_workbench.models.recorded import chunks_from_reply, reply_from_response


def reply(
    content: str = "", calls: list[tuple[str, str, str]] | None = None, usage: tuple[int, int] = (11, 7)
) -> dict[str, Any]:
    """A whole litellm response, as a dict."""
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}
            for call_id, name, arguments in calls
        ]
    return {
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]},
    }


def delta(
    index: int, call_id: str | None = None, name: str | None = None, arguments: str | None = None
) -> dict[str, Any]:
    """One streamed chunk carrying one tool-call piece."""
    function: dict[str, Any] = {"name": name, "arguments": arguments}
    call = {"index": index, "id": call_id, "function": function, "type": "function"}
    return {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [call]}, "finish_reason": None}]}


def text_chunk(text: str) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]}


def connection_error() -> APIConnectionError:
    return APIConnectionError(message="Connection refused", llm_provider="ollama_chat", model="qwen3.8:27b")


def auth_error() -> AuthenticationError:
    return AuthenticationError(message="key expired", llm_provider="anthropic", model="claude")


def bad_request() -> BadRequestError:
    return BadRequestError(message="bad request", llm_provider="ollama_chat", model="qwen3.8:27b")


class FailingStream:
    """A stream that raises on its first chunk."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __iter__(self) -> Iterator[Any]:
        raise self.error
        yield  # pragma: no cover

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._agen()

    async def _agen(self) -> AsyncIterator[Any]:
        raise self.error
        yield  # pragma: no cover


class FakeLitellm:
    """Answers each request with the next scripted item: a response dict, a list of chunk dicts for a stream, a
    ``FailingStream``, or an exception to raise."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    def completion(self, **request: Any) -> Any:
        item = self._next(request)
        return iter(item) if isinstance(item, list) else item

    async def acompletion(self, **request: Any) -> Any:
        item = self._next(request)
        return _aiter(item) if isinstance(item, list) else item

    def _next(self, request: dict[str, Any]) -> Any:
        """The next item; a whole response asked for as a stream comes as its chunks."""
        self.requests.append(request)
        if not self.script:
            raise AssertionError("the model was called more often than the script allows")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if request.get("stream") and isinstance(item, dict):
            return list(chunks_from_reply(reply_from_response(item), str(request.get("model", ""))))
        return item


async def _aiter(items: list[Any]) -> AsyncIterator[Any]:
    for item in items:
        yield item


def scripted(layer: ModelLayer, role: Role, *script: Any) -> tuple[RoleChatModel, FakeLitellm]:
    """The layer's model for the role, answering from the script."""
    model = layer.model(role)
    fake = FakeLitellm(*script)
    model.client = fake
    return model, fake
