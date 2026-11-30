"""The model layer against stand-in model servers on this machine, through litellm itself (plan, M2): which failures
are an outage, a refused key, or neither; streamed usage; and each role's requests and key going to its own server."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import litellm
import pytest
from langchain_core.messages import HumanMessage
from litellm.exceptions import APIConnectionError
from pydantic import SecretStr, ValidationError

from goldilocks_workbench.models import (
    Credential,
    LayerSettings,
    ModelLayer,
    ModelOutage,
    ModelSettings,
    RefreshingCredential,
    RetryPolicy,
    Role,
    StaticCredential,
)

HI = [HumanMessage("hi")]


@dataclass
class StandIn:
    """What a stand-in server answers, in order, and what it was sent."""

    answers: list[Any]
    seen: list[dict[str, Any]] = field(default_factory=list)
    delay: float = 0.0
    port: int = 0

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def ollama_reply(stream: bool) -> bytes:
    done = {"done": True, "done_reason": "stop", "prompt_eval_count": 12, "eval_count": 3}
    base = {"model": "qwen3.8:27b", "created_at": "2026-11-30T00:00:00Z"}
    if not stream:
        return json.dumps({**base, "message": {"role": "assistant", "content": "Hello"}, **done}).encode()
    lines = [
        {**base, "message": {"role": "assistant", "content": "Hel"}, "done": False},
        {**base, "message": {"role": "assistant", "content": "lo"}, "done": False},
        {**base, "message": {"role": "assistant", "content": ""}, **done},
    ]
    return "".join(json.dumps(line) + "\n" for line in lines).encode()


def openai_reply() -> bytes:
    return json.dumps(
        {
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "qwen",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        }
    ).encode()


@contextmanager
def stand_in(*answers: Any, delay: float = 0.0) -> Iterator[StandIn]:
    """A server answering each request with the next status (200 gives a model reply), recording what it got."""
    state = StandIn(list(answers), delay=delay)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._send(200, b'{"version": "0.40.16"}')

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            if "messages" not in body:  # litellm asks Ollama about the model first, at times
                self._send(200, b"{}")
                return
            state.seen.append({"body": body, "authorization": self.headers.get("authorization")})
            time.sleep(state.delay)
            status = state.answers.pop(0) if state.answers else 200
            if status != 200:
                self._send(status, json.dumps({"error": f"status {status}"}).encode())
            elif self.path.startswith("/v1/"):
                self._send(200, openai_reply())
            else:
                self._send(200, ollama_reply(bool(body.get("stream"))))

        def _send(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    class Quiet(ThreadingHTTPServer):
        def handle_error(self, request: Any, client_address: Any) -> None:
            pass  # a client that stopped waiting (the timeout test) breaks the pipe; nothing to report

    server = Quiet(("127.0.0.1", 0), Handler)
    state.port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def layer_for(base: str, **kwargs: Any) -> ModelLayer:
    stream = kwargs.pop("stream", False)
    model = kwargs.pop("model", "ollama_chat/qwen3.8:27b")
    timeout = kwargs.pop("timeout_s", 5.0)
    settings = ModelSettings(model=model, api_base=base, timeout_s=timeout, stream=stream)
    return ModelLayer(LayerSettings(driver=settings), retry=RetryPolicy(waits=(0.0, 0.0)), **kwargs)


def test_a_model_the_server_does_not_have_is_raised_at_once_not_as_an_outage() -> None:
    with stand_in(404, 200) as server:
        models = layer_for(server.base)
        with pytest.raises(Exception) as raised:
            models.model(Role.DRIVER).invoke(HI)
        assert not isinstance(raised.value, ModelOutage)
        assert len(server.seen) == 1
        assert models.health.down() == {}
        assert models.meter.snapshot()["driver"].failures == 1


def test_a_rejected_request_is_raised_at_once() -> None:
    with stand_in(400) as server:
        models = layer_for(server.base)
        with pytest.raises(Exception) as raised:
            models.model(Role.DRIVER).invoke(HI)
        assert not isinstance(raised.value, ModelOutage)
        assert len(server.seen) == 1


def test_a_server_error_is_retried_then_an_outage() -> None:
    with stand_in(503, 500, 502) as server:
        models = layer_for(server.base)
        with pytest.raises(ModelOutage):
            models.model(Role.DRIVER).invoke(HI)
        assert len(server.seen) == 3
        assert set(models.health.down()) == {"driver"}


def test_a_server_error_then_an_answer_is_one_retry() -> None:
    with stand_in(503, 200) as server:
        models = layer_for(server.base)
        assert models.model(Role.DRIVER).invoke(HI).content == "Hello"
        usage = models.meter.snapshot()["driver"]
        assert (usage.calls, usage.retries, usage.input_tokens, usage.output_tokens) == (2, 1, 12, 3)


def test_a_server_that_cannot_be_reached_is_an_outage() -> None:
    models = layer_for("http://127.0.0.1:9")
    with pytest.raises(ModelOutage):
        models.model(Role.DRIVER).invoke(HI)
    assert models.meter.snapshot()["driver"].calls == 3


def test_an_address_without_its_scheme_is_refused_by_the_settings_and_is_never_an_outage() -> None:
    """A configuration error that waiting would not fix: refused when the settings are read, and raised at once if a
    model is given such an address all the same (litellm keeps ``httpx.UnsupportedProtocol`` in the chain)."""
    with pytest.raises(ValidationError, match="api_base"):
        ModelSettings(api_base="127.0.0.1:11434")
    models = layer_for("http://127.0.0.1:9")
    model = models.model(Role.DRIVER)
    model.api_base = "127.0.0.1:9"
    with pytest.raises(APIConnectionError):
        model.invoke(HI)
    assert models.meter.snapshot()["driver"].calls == 1
    assert models.health.down() == {}


def test_a_refused_key_on_ollama_is_fetched_again_and_sent_once_more() -> None:
    keys = iter(["old-key", "new-key"])
    credential = RefreshingCredential(lambda: Credential(key=SecretStr(next(keys))))
    with stand_in(401, 200) as server:
        models = layer_for(server.base, credentials={Role.DRIVER: credential})
        assert models.model(Role.DRIVER).invoke(HI).content == "Hello"
        assert [seen["authorization"] for seen in server.seen] == ["Bearer old-key", "Bearer new-key"]


def test_a_vllm_server_that_does_not_answer_in_time_is_an_outage() -> None:
    with stand_in(200, 200, 200, delay=2.0) as server:
        models = layer_for(f"{server.base}/v1", model="hosted_vllm/qwen3.8-27b", timeout_s=0.3)
        with pytest.raises(ModelOutage):
            models.model(Role.DRIVER).invoke(HI)
        assert len(server.seen) == 3  # no hidden retries inside litellm's client


def test_a_streamed_reply_reports_its_tokens() -> None:
    with stand_in(200) as server:
        models = layer_for(server.base, stream=True)
        assert models.model(Role.DRIVER).invoke(HI).content == "Hello"
        usage = models.meter.snapshot()["driver"]
        assert (usage.input_tokens, usage.output_tokens, usage.unknown_usage) == (12, 3, 0)


def test_each_roles_requests_and_key_go_to_its_own_server() -> None:
    with stand_in(503, 200, 200) as first, stand_in(200, 200) as second:
        settings = LayerSettings(
            driver=ModelSettings(api_base=first.base, timeout_s=5.0),
            planner=ModelSettings(api_base=second.base, timeout_s=5.0),
        )
        models = ModelLayer(
            settings,
            retry=RetryPolicy(waits=(0.3, 0.3)),
            credentials={Role.DRIVER: StaticCredential("driver-secret"), Role.PLANNER: StaticCredential("planner-key")},
        )
        driver = threading.Thread(target=lambda: models.model(Role.DRIVER).invoke(HI))
        driver.start()
        time.sleep(0.1)  # the planner calls while the driver waits to retry
        models.model(Role.PLANNER).invoke(HI)
        driver.join()
        assert {seen["authorization"] for seen in first.seen} == {"Bearer driver-secret"}
        assert {seen["authorization"] for seen in second.seen} == {"Bearer planner-key"}
        assert len(first.seen) == 2 and len(second.seen) == 1
        assert getattr(litellm, "api_base", None) is None
        assert getattr(litellm, "api_key", None) is None


def test_keys_from_the_environment_never_show(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-the-environment")
    model = ModelLayer().model(Role.DRIVER)
    assert "sk-from-the-environment" not in repr(model)
    assert model.anthropic_api_key is None


def test_the_probe_says_whether_ollama_answers_again() -> None:
    with stand_in() as server:
        assert layer_for(server.base).probe(Role.DRIVER) is True
    assert layer_for("http://127.0.0.1:9").probe(Role.DRIVER) is False
