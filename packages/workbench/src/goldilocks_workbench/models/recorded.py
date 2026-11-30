"""Model replies recorded once and replayed (plan, M2: "recorded-reply mode"; hook 13: "recorded replies"; the
proof's "recorded-reply model tests" and the Playwright smoke of M4 and A2).

In ``record`` mode every attempt reaches the model, and its reply is written to a JSON Lines file under the digest of
the request. In ``replay`` mode nothing reaches a model: the reply recorded under the request's digest is returned,
and a request with no recording fails loudly (``RecordingMissing``), as the replay tier's stand-in codes do, so a
change to a prompt, a tool or a schema shows offline. The digest covers every field of the request but those that say
where and how it is sent (``VOLATILE_KEYS``): where it is served, the key, the timeout, whether the reply is streamed.
A reply is kept in one form, its text, tool calls and usage, and given back whole or as a stream as the request asks.
A recording holds the request too, so that a miss can be compared by eye; recordings are made on public cases only,
since they are committed as fixtures.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from goldilocks_workbench.models.split import ToolCallSplitter

Mode = Literal["live", "record", "replay"]

VOLATILE_KEYS: Final = frozenset(
    {
        "api_base",
        "api_key",
        "timeout",
        "stream",
        "stream_options",
        "extra_headers",
        "max_retries",
        "base_model",
        "metadata",
    }
)
"""The request's fields the digest leaves out: where and how it is sent, not what the model sees. Every other field,
``model_kwargs`` included, is covered."""


class RecordingMissing(LookupError):
    """A replayed request has no recording; record it, or find what changed in the request."""

    def __init__(self, digest: str, path: Path) -> None:
        super().__init__(f"no recorded reply for request {digest} in {path}")
        self.digest = digest


class RecordedCall(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    name: str
    arguments: str
    """The arguments as the model wrote them, JSON text that may be invalid."""


class RecordedReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    content: str = ""
    tool_calls: tuple[RecordedCall, ...] = ()
    finish_reason: str | None = "stop"
    usage: dict[str, int] | None = None


class Recording(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    digest: str
    role: str
    request: dict[str, Any] = Field(default_factory=dict)
    reply: RecordedReply


def request_view(request: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a litellm request that the digest covers, as plain JSON."""
    view = {key: value for key, value in request.items() if key not in VOLATILE_KEYS and value is not None}
    loaded: dict[str, Any] = json.loads(json.dumps(view, sort_keys=True, default=_plain))
    return loaded


def _plain(value: Any) -> Any:
    """A JSON form for what ``json`` cannot write: a Pydantic model class as its schema, so that editing the schema
    changes the digest; anything else as its text."""
    if isinstance(value, type) and issubclass(value, BaseModel):
        return value.model_json_schema()
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    return str(value)


def digest(request: Mapping[str, Any]) -> str:
    text = json.dumps(request_view(request), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def reply_from_response(response: Mapping[str, Any]) -> RecordedReply:
    """The reply in a whole litellm response, as a dict."""
    choice = response["choices"][0]
    message = choice.get("message") or {}
    calls = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        calls.append(
            RecordedCall(
                id=str(call.get("id") or ""),
                name=str(function.get("name") or ""),
                arguments=_arguments_text(function.get("arguments")),
            )
        )
    usage = response.get("usage")
    return RecordedReply(
        content=str(message.get("content") or ""),
        tool_calls=tuple(calls),
        finish_reason=choice.get("finish_reason"),
        usage=_usage(usage),
    )


class StreamRecorder:
    """Folds a litellm stream, chunk by chunk as dicts, into one reply, with the parallel-call split applied."""

    def __init__(self) -> None:
        self._content: list[str] = []
        self._calls: dict[int, dict[str, str]] = {}
        self._splitter = ToolCallSplitter()
        self.finish_reason: str | None = None
        self.usage: dict[str, int] | None = None

    def add(self, chunk: Mapping[str, Any]) -> None:
        if chunk.get("usage"):
            self.usage = _usage(chunk["usage"])
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                self._content.append(str(delta["content"]))
            for call in delta.get("tool_calls") or []:
                function = call.get("function") or {}
                index = self._splitter.index_for(call.get("index"), call.get("id"))
                slot = self._calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                if call.get("id"):
                    slot["id"] = str(call["id"])
                if function.get("name"):
                    slot["name"] = str(function["name"])
                if function.get("arguments"):
                    slot["arguments"] += _arguments_text(function["arguments"])
            if choice.get("finish_reason"):
                self.finish_reason = str(choice["finish_reason"])

    def reply(self) -> RecordedReply:
        calls = tuple(RecordedCall(**self._calls[index]) for index in sorted(self._calls))
        return RecordedReply(
            content="".join(self._content), tool_calls=calls, finish_reason=self.finish_reason, usage=self.usage
        )


def response_from_reply(reply: RecordedReply, model: str) -> dict[str, Any]:
    """A whole litellm-shaped response for ChatLiteLLM's ``_create_chat_result``."""
    message: dict[str, Any] = {"role": "assistant", "content": reply.content}
    if reply.tool_calls:
        message["tool_calls"] = [
            {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
            for call in reply.tool_calls
        ]
    return {
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": reply.finish_reason}],
        "usage": dict(reply.usage or {}),
    }


def chunks_from_reply(reply: RecordedReply, model: str) -> Iterator[dict[str, Any]]:
    """The reply as litellm-shaped stream chunks for ChatLiteLLM's ``_stream``: its text, then each call at an index
    of its own, then the end with the usage."""
    if reply.content:
        yield _chunk(model, {"role": "assistant", "content": reply.content})
    for index, call in enumerate(reply.tool_calls):
        function = {"name": call.name, "arguments": call.arguments}
        yield _chunk(
            model, {"role": "assistant", "tool_calls": [{"index": index, "id": call.id, "function": function}]}
        )
    yield {**_chunk(model, {}, finish_reason=reply.finish_reason), "usage": dict(reply.usage or {}) or None}


class Recordings:
    """A JSON Lines file of recordings, read once and appended to; safe from several threads."""

    def __init__(self, path: Path, mode: Literal["record", "replay"]) -> None:
        self.path = path
        self.mode = mode
        self._lock = threading.Lock()
        self._by_digest: dict[str, Recording] = {}
        if path.exists():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if line.strip():
                    try:
                        recording = Recording.model_validate_json(line)
                    except ValueError as error:
                        raise ValueError(f"{path}:{number}: not a recording ({error})") from error
                    self._by_digest[recording.digest] = recording

    def find(self, request: Mapping[str, Any]) -> RecordedReply:
        key = digest(request)
        with self._lock:
            recording = self._by_digest.get(key)
        if recording is None:
            raise RecordingMissing(key, self.path)
        return recording.reply

    def keep(self, role: str, request: Mapping[str, Any], reply: RecordedReply) -> None:
        recording = Recording(digest=digest(request), role=role, request=request_view(request), reply=reply)
        with self._lock:
            self._by_digest[recording.digest] = recording
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # A recording holds its whole request: readable by its owner only, until it is reviewed and committed.
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(descriptor, "a", encoding="utf-8") as file:
                file.write(recording.model_dump_json() + "\n")


def _chunk(model: str, delta: dict[str, Any], finish_reason: str | None = None) -> dict[str, Any]:
    return {"model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}


def _arguments_text(arguments: Any) -> str:
    if arguments is None:
        return ""
    return arguments if isinstance(arguments, str) else json.dumps(arguments, sort_keys=True)


def _usage(usage: Any) -> dict[str, int] | None:
    if not isinstance(usage, Mapping):
        return None
    kept = {key: usage[key] for key in ("prompt_tokens", "completion_tokens") if isinstance(usage.get(key), int)}
    return kept or None
