"""The model layer (plan, M2; D11): roles and their requests, counters that count retries, the outage state, keys that
refresh, the refusal of tools with a response format, and recorded replies."""

from __future__ import annotations

import asyncio
import json
import stat
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from model_fakes import (
    FailingStream,
    auth_error,
    bad_request,
    connection_error,
    delta,
    reply,
    scripted,
    text_chunk,
)
from pydantic import BaseModel, SecretStr

from goldilocks_workbench.budgets import load_budgets
from goldilocks_workbench.models import (
    Credential,
    EventLog,
    HealthChange,
    LayerSettings,
    ModelLayer,
    ModelOutage,
    ModelSettings,
    RecordingMissing,
    Recordings,
    RefreshingCredential,
    RetryPolicy,
    Role,
    StaticCredential,
    ToolsWithFormat,
    UsageMeter,
)

NO_WAIT = RetryPolicy(waits=(0.0, 0.0))
HI = [HumanMessage("hi")]


def layer(**kwargs: Any) -> ModelLayer:
    return ModelLayer(retry=kwargs.pop("retry", NO_WAIT), **kwargs)


# Roles and their requests.


def test_every_role_defaults_to_qwen_with_the_budgets_sizes() -> None:
    budgets = load_budgets()
    settings = LayerSettings()
    for role in Role:
        role_settings = settings.for_role(role)
        assert role_settings.model == "ollama_chat/qwen3.8:27b"
        assert role_settings.base == "http://127.0.0.1:11434"
        assert role_settings.num_ctx == budgets.context.num_ctx == 32768
        assert role_settings.max_tokens == budgets.context.reply_reserve


def test_the_request_carries_num_ctx_thinking_off_and_qwen_sampling() -> None:
    """S1a's advice: a test checks the captured request (answer 1: ChatLiteLLM drops its own top_p field, so top_p
    also goes in model_kwargs; thinking-off is needed; num_ctx is sent explicitly)."""
    model, fake = scripted(layer(), Role.DRIVER, reply("hello"))
    assert model.invoke(HI).content == "hello"
    request = fake.requests[0]
    assert request["model"] == "ollama_chat/qwen3.8:27b"
    assert request["api_base"] == "http://127.0.0.1:11434"
    assert request["num_ctx"] == 32768
    assert request["max_tokens"] == 4096
    assert request["reasoning_effort"] == "none"
    assert request["temperature"] == 0.7
    assert request["top_p"] == 0.8


def test_a_cloud_model_gets_none_of_the_self_hosted_options() -> None:
    settings = LayerSettings(driver=ModelSettings(model="anthropic/claude-sonnet-5"))
    model, fake = scripted(layer(settings=settings), Role.DRIVER, reply("hi"))
    model.invoke(HI)
    request = fake.requests[0]
    assert request["api_base"] is None
    assert request.get("num_ctx") is None
    assert "reasoning_effort" not in request
    assert request.get("temperature") is None
    assert "top_p" not in request


def test_a_reply_reserve_that_fills_the_context_is_refused() -> None:
    with pytest.raises(ValueError, match="must leave room"):
        ModelSettings(num_ctx=4096, max_tokens=4096)


def test_each_role_has_its_own_model_and_counters() -> None:
    models = layer()
    driver, _ = scripted(models, Role.DRIVER, reply("a"))
    router, _ = scripted(models, Role.ROUTER, reply("b"), reply("c"))
    driver.invoke(HI)
    router.invoke(HI)
    router.invoke(HI)
    counts = models.meter.snapshot()
    assert counts["driver"].calls == 1
    assert counts["router"].calls == 2
    assert counts["router"].input_tokens == 22
    assert models.model(Role.DRIVER) is driver


# Tools and a response format are never sent together (S1a, answer 4).


class Choice(BaseModel):
    task: str


def test_tools_with_a_response_format_are_refused_before_anything_is_sent() -> None:
    models = layer()
    model, fake = scripted(models, Role.ROUTER, reply("{}"))
    both = model.bind_tools([Choice]).bind(response_format={"type": "json_schema", "json_schema": {"name": "x"}})
    with pytest.raises(ToolsWithFormat):
        both.invoke(HI)
    assert fake.requests == []
    assert models.meter.snapshot() == {}


def test_a_forced_choice_goes_as_a_response_format_without_tools() -> None:
    model, fake = scripted(layer(), Role.ROUTER, reply('{"task": "scf"}'))
    assert model.with_structured_output(Choice, method="json_schema").invoke(HI) == Choice(task="scf")
    request = fake.requests[0]
    assert request["response_format"]["type"] == "json_schema"
    assert not request.get("tools")
    assert "tool_choice" not in request


# Counters count retries; outages are a state of their own (D33.4).


def test_counters_count_retries() -> None:
    models = layer()
    model, fake = scripted(models, Role.DRIVER, connection_error(), reply("back", usage=(5, 3)))
    assert model.invoke(HI).content == "back"
    counts = models.meter.snapshot()["driver"]
    assert (counts.calls, counts.retries, counts.failures) == (2, 1, 1)
    assert (counts.input_tokens, counts.output_tokens) == (5, 3)
    assert len(fake.requests) == 2


def test_an_outage_after_the_retries_marks_the_model_down_and_the_next_answer_up() -> None:
    models = layer()
    changes: list[HealthChange] = []
    models.health.subscribe(changes.append)
    model, fake = scripted(models, Role.DRIVER, connection_error(), connection_error(), connection_error(), reply("ok"))
    with pytest.raises(ModelOutage) as raised:
        model.invoke(HI)
    assert raised.value.role == "driver"
    assert raised.value.reason == "APIConnectionError"
    assert [(c.role, c.health) for c in changes] == [("driver", "down")]
    assert set(models.health.down()) == {"driver"}
    counts = models.meter.snapshot()["driver"]
    assert (counts.calls, counts.retries, counts.failures) == (3, 2, 3)
    assert len(fake.requests) == 3
    model.invoke(HI)
    assert [(c.role, c.health) for c in changes] == [("driver", "down"), ("driver", "up")]
    assert models.health.down() == {}


def test_an_error_that_waiting_would_not_fix_is_raised_at_once() -> None:
    models = layer()
    model, fake = scripted(models, Role.DRIVER, bad_request(), reply("never"))
    with pytest.raises(Exception, match="bad request"):
        model.invoke(HI)
    assert len(fake.requests) == 1
    assert models.health.down() == {}
    assert models.meter.snapshot()["driver"].failures == 1


def test_the_retry_waits_are_the_policys(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    models = layer(retry=RetryPolicy(waits=(0.01, 0.02)))
    model, _ = scripted(models, Role.DRIVER, connection_error(), connection_error(), reply("ok"))
    monkeypatch.setattr(time, "sleep", slept.append)
    model.invoke(HI)
    assert slept == [0.01, 0.02]


def test_async_calls_retry_and_count_alike() -> None:
    models = layer()
    model, _ = scripted(models, Role.PLANNER, connection_error(), reply("async"))
    assert asyncio.run(model.ainvoke(HI)).content == "async"
    counts = models.meter.snapshot()["planner"]
    assert (counts.calls, counts.retries) == (2, 1)


def test_a_stream_that_fails_on_its_first_chunk_is_retried() -> None:
    models = layer()
    model, _ = scripted(models, Role.DRIVER, FailingStream(connection_error()), [text_chunk("streamed")])
    model.streaming = True
    assert model.invoke(HI).content == "streamed"
    assert models.meter.snapshot()["driver"].retries == 1


def test_an_async_stream_that_fails_on_its_first_chunk_is_retried() -> None:
    models = layer()
    model, _ = scripted(models, Role.DRIVER, FailingStream(connection_error()), [text_chunk("a"), text_chunk("b")])
    model.streaming = True
    assert asyncio.run(model.ainvoke(HI)).content == "ab"


def test_a_stream_cut_off_by_an_outage_raises_the_outage() -> None:
    models = layer()

    def cut() -> Any:
        yield text_chunk("half")
        raise connection_error()

    model, fake = scripted(models, Role.DRIVER, reply("unused"))
    fake.script = [cut()]
    model.streaming = True
    with pytest.raises(ModelOutage):
        model.invoke(HI)
    assert set(models.health.down()) == {"driver"}


# Keys.


def test_a_refused_key_is_fetched_again_and_the_attempt_sent_once_more() -> None:
    keys = iter(["old", "new"])
    credential = RefreshingCredential(lambda: Credential(key=SecretStr(next(keys))))
    models = layer(credentials={Role.DRIVER: credential})
    model, fake = scripted(models, Role.DRIVER, auth_error(), reply("ok"))
    assert model.invoke(HI).content == "ok"
    assert [request["api_key"] for request in fake.requests] == ["old", "new"]
    assert models.meter.snapshot()["driver"].retries == 1


def test_a_key_refused_twice_is_raised() -> None:
    models = layer(credentials={Role.DRIVER: StaticCredential("k")})
    model, fake = scripted(models, Role.DRIVER, auth_error(), auth_error(), reply("never"))
    with pytest.raises(Exception, match="key expired"):
        model.invoke(HI)
    assert len(fake.requests) == 2


def test_a_key_is_fetched_again_before_it_expires() -> None:
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    clock = [now]
    fetched: list[int] = []

    def fetch() -> Credential:
        fetched.append(1)
        return Credential(key=SecretStr(f"k{len(fetched)}"), expires_at=clock[0] + timedelta(minutes=10))

    credential = RefreshingCredential(fetch, margin=timedelta(minutes=1), clock=lambda: clock[0])
    assert credential.current() == "k1"
    clock[0] = now + timedelta(minutes=8)
    assert credential.current() == "k1"
    clock[0] = now + timedelta(minutes=9, seconds=30)
    assert credential.current() == "k2"
    assert "k2" not in repr(credential)
    assert "secret" not in repr(StaticCredential("secret"))


# The event log.


def test_the_event_log_has_one_line_per_attempt_readable_only_by_its_owner(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "model-calls.jsonl"
    models = layer(meter=UsageMeter(EventLog(log)), credentials={Role.DRIVER: StaticCredential("sk-secret")})
    model, _ = scripted(models, Role.DRIVER, connection_error(), reply("the reply text"))
    model.invoke([HumanMessage("the user's question")])
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert [(line["attempt"], line["outcome"], line["error"]) for line in lines] == [
        (1, "error", "APIConnectionError"),
        (2, "ok", None),
    ]
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    text = log.read_text()
    for private in ("sk-secret", "the reply text", "the user's question", "Connection refused"):
        assert private not in text


# Recorded replies.


def test_a_recorded_reply_replays_whole_and_streamed(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    recording = layer(recordings=Recordings(path, "record"))
    model, _ = scripted(recording, Role.DRIVER, reply("", [("c1", "search", '{"formula": "GaAs"}')]))
    recorded = model.invoke(HI)
    assert recorded.tool_calls[0]["args"] == {"formula": "GaAs"}

    replaying = layer(recordings=Recordings(path, "replay"))
    model, fake = scripted(replaying, Role.DRIVER)
    whole = model.invoke(HI)
    model.streaming = True
    streamed = model.invoke(HI)
    for message in (whole, streamed):
        assert isinstance(message, AIMessage)
        assert [(c["id"], c["name"], c["args"]) for c in message.tool_calls] == [("c1", "search", {"formula": "GaAs"})]
    assert fake.requests == []
    counts = replaying.meter.snapshot()["driver"]
    assert (counts.calls, counts.replayed) == (2, 2)


def test_a_streamed_reply_is_recorded_with_its_calls_kept_apart(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    recording = layer(recordings=Recordings(path, "record"))
    model, _ = scripted(
        recording,
        Role.DRIVER,
        [delta(0, "a", "dft_settings", '{"group": "job"}'), delta(0, "b", "dft_settings", '{"group": "k_sampling"}')],
    )
    model.streaming = True
    model.invoke(HI)
    replayed = layer(recordings=Recordings(path, "replay"))
    model, _ = scripted(replayed, Role.DRIVER)
    message = asyncio.run(model.ainvoke(HI))
    assert [(c["id"], c["args"]) for c in message.tool_calls] == [
        ("a", {"group": "job"}),
        ("b", {"group": "k_sampling"}),
    ]


def test_a_request_with_no_recording_fails_loudly(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    model, _ = scripted(layer(recordings=Recordings(path, "record")), Role.DRIVER, reply("hi"))
    model.invoke(HI)
    model, _ = scripted(layer(recordings=Recordings(path, "replay")), Role.DRIVER)
    with pytest.raises(RecordingMissing):
        model.invoke([HumanMessage("a different question")])


def test_the_digest_ignores_where_the_model_is_served_and_the_key(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    model, _ = scripted(layer(recordings=Recordings(path, "record")), Role.DRIVER, reply("hi"))
    model.invoke(HI)
    elsewhere = LayerSettings(driver=ModelSettings(api_base="http://gpu.example:11434"))
    replay = layer(
        settings=elsewhere, recordings=Recordings(path, "replay"), credentials={Role.DRIVER: StaticCredential("k")}
    )
    model, _ = scripted(replay, Role.DRIVER)
    assert model.invoke(HI).content == "hi"


def test_a_damaged_recordings_file_names_its_line(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    path.write_text('{"digest": "x"}\n')
    with pytest.raises(ValueError, match=r"replies\.jsonl:1"):
        Recordings(path, "replay")


# The probe.


def test_the_probe_says_whether_ollama_answers() -> None:
    down = ModelLayer(LayerSettings(driver=ModelSettings(api_base="http://127.0.0.1:9")))
    assert down.probe(Role.DRIVER) is False


def test_the_probe_of_a_replaying_layer_answers(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    path.write_text("")
    assert ModelLayer(recordings=Recordings(path, "replay")).probe(Role.DRIVER) is True


def test_the_probe_of_a_model_not_on_ollama_marks_nothing_and_keeps_no_recording(tmp_path: Path) -> None:
    """A one-token call, one attempt with the probe's timeout, counted; it neither marks the model up nor down, so no
    listener hears of it, and it records nothing: only the resumed run's own call marks the model up."""
    path = tmp_path / "replies.jsonl"
    vllm = "hosted_vllm/qwen3.8-27b"
    settings = LayerSettings(driver=ModelSettings(model=vllm, api_base="http://gpu.example:8000/v1", stream=True))
    models = layer(settings=settings, recordings=Recordings(path, "record"))
    changes: list[HealthChange] = []
    models.health.subscribe(changes.append)
    models.health.mark_down("driver", vllm, "APIConnectionError")
    _, fake = scripted(models, Role.DRIVER, reply("pong"), connection_error())
    assert models.probe(Role.DRIVER) is True
    assert models.probe(Role.DRIVER) is False
    assert [change.health for change in changes] == ["down"]
    assert set(models.health.down()) == {"driver"}
    assert [(request["max_tokens"], request["timeout"]) for request in fake.requests] == [(1, 5.0), (1, 5.0)]
    counts = models.meter.snapshot()["driver"]
    assert (counts.calls, counts.retries, counts.failures) == (2, 0, 1)
    assert not path.exists()
    assert models.model(Role.DRIVER).recordings is not None
