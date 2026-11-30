"""The pause and card protocol's parts (plan, M2): typed pauses, cards, the strict check of answers, rejections from
text; and the notifier's delivery by owner."""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime

import pytest
from langgraph.types import Interrupt
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.server.notify import QUEUE_SIZE, ModelHealthEvent, Notifier, RunStateEvent
from goldilocks_workbench.server.pauses import (
    CHOOSE,
    CONFIRM,
    AnswerRefused,
    ChoosePayload,
    ConfirmPayload,
    Option,
    PauseKind,
    PauseKinds,
    UntypedPause,
    card,
    check_answer,
    pause,
    rejection,
)

KINDS = PauseKinds()


def pending(value: object, pause_id: str = "p-1") -> Interrupt:
    return Interrupt(value=value, id=pause_id)


def choose_value() -> dict[str, object]:
    payload = ChoosePayload(question="Which?", options=(Option(id="a", label="A"), Option(id="b", label="B")))
    return {"kind": "choose", "payload": payload.model_dump(mode="json")}


def test_a_typed_pause_becomes_a_card_with_its_answer_schema() -> None:
    shown = card(pending(choose_value()), KINDS)
    assert (shown.pause_id, shown.kind) == ("p-1", "choose")
    assert shown.payload["options"] == [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    assert set(shown.answer_schema["properties"]) == {"choice", "feedback"}


@pytest.mark.parametrize(
    "value",
    [
        "a bare string",
        {"kind": "choose"},
        {"kind": "choose", "payload": {"question": "Which?"}},
        {"kind": "unknown", "payload": {}},
        {"kind": "choose", "payload": {"question": "Which?", "options": [{"id": "a", "label": "A"}]}, "extra": 1},
    ],
)
def test_an_untyped_pause_is_refused_rather_than_shown(value: object) -> None:
    with pytest.raises(UntypedPause):
        card(pending(value), KINDS)


def test_an_answer_is_checked_strictly_with_every_problem_at_once() -> None:
    shown = card(pending(choose_value()), KINDS)
    assert check_answer(shown, {"choice": "a"}, KINDS) == {"choice": "a", "feedback": None}
    assert check_answer(shown, {"choice": None, "feedback": "neither"}, KINDS)["feedback"] == "neither"
    with pytest.raises(AnswerRefused) as refused:
        check_answer(shown, {"choice": 1, "feedback": 2, "other": 3}, KINDS)
    assert len(refused.value.problems) == 3
    assert any(problem.startswith("other:") for problem in refused.value.problems)
    bad_answers: list[object] = ["a", None, [], {"choice": True}, {"choice": "a", "feedback": "x" * 4001}]
    bad_answers.append({"choice": float("nan")})
    for bad in bad_answers:
        with pytest.raises(AnswerRefused):
            check_answer(shown, bad, KINDS)


def test_a_confirmation_takes_arguments_with_edit_only() -> None:
    value = {"kind": "confirm", "payload": ConfirmPayload(title="Submit 3 jobs").model_dump(mode="json")}
    shown = card(pending(value), KINDS)
    assert check_answer(shown, {"decision": "approve"}, KINDS)["decision"] == "approve"
    assert check_answer(shown, {"decision": "edit", "arguments": {"jobs": 2}}, KINDS)["arguments"] == {"jobs": 2}
    for bad in ({"decision": "edit"}, {"decision": "approve", "arguments": {}}, {"decision": "maybe"}):
        with pytest.raises(AnswerRefused):
            check_answer(shown, bad, KINDS)


def test_text_rejects_each_kind_with_feedback() -> None:
    chosen = card(pending(choose_value()), KINDS)
    assert rejection(chosen, "the rocksalt one", KINDS) == {"choice": None, "feedback": "the rocksalt one"}
    confirm = card(pending({"kind": "confirm", "payload": {"title": "Run it"}}), KINDS)
    assert rejection(confirm, "not now", KINDS) == {"decision": "reject", "arguments": None, "feedback": "not now"}
    assert len(rejection(confirm, "x" * 10_000, KINDS)["feedback"]) == 4000


class Rating(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    stars: tuple[int, ...]


def test_a_kind_that_cannot_be_rejected_refuses_text_and_a_json_array_fits_a_tuple() -> None:
    rate = PauseKind("rate", Rating, Rating)
    kinds = KINDS.with_kinds([rate])
    shown = card(pending({"kind": "rate", "payload": {"stars": [1, 2]}}), kinds)
    assert check_answer(shown, {"stars": [5]}, kinds) == {"stars": [5]}
    with pytest.raises(AnswerRefused):
        rejection(shown, "no", kinds)
    with pytest.raises(ValueError, match="already known"):
        kinds.with_kinds([rate])


def test_a_pause_takes_its_kinds_payload_only() -> None:
    with pytest.raises(TypeError):
        pause(CONFIRM, ChoosePayload(question="Which?", options=(Option(id="a", label="A"),)))
    assert CHOOSE.reject is not None


# The notifier.


def test_events_reach_their_owner_and_everyones_reach_all() -> None:
    async def go() -> tuple[list[str], list[str]]:
        notifier = Notifier()
        async with notifier.listen("a") as mine, notifier.listen("b") as theirs:
            notifier.publish(RunStateEvent(thread_id="t-a", state="paused"), "a")
            notifier.publish(RunStateEvent(thread_id="t-b", state="finished"), "b")
            health = ModelHealthEvent(role="driver", model="m", health="down", since=datetime.now(UTC))
            notifier.publish(health)
            await asyncio.sleep(0)
            return [_name(mine.get_nowait()) for _ in range(mine.qsize())], [
                _name(theirs.get_nowait()) for _ in range(theirs.qsize())
            ]

    mine, theirs = asyncio.run(go())
    assert mine == ["t-a", "driver"]
    assert theirs == ["t-b", "driver"]


def test_events_published_from_another_thread_arrive_and_a_slow_listener_loses_the_oldest() -> None:
    async def go() -> tuple[int, str, int]:
        notifier = Notifier()
        async with notifier.listen("a") as queue:

            def flood() -> None:
                for n in range(QUEUE_SIZE + 5):
                    notifier.publish(RunStateEvent(thread_id=f"t-{n}", state="paused"), "a")

            worker = threading.Thread(target=flood)
            worker.start()
            worker.join()
            await asyncio.sleep(0.05)
            size = queue.qsize()
            first = _name(queue.get_nowait())
        return size, first, notifier.listeners()

    size, first, after = asyncio.run(go())
    assert size == QUEUE_SIZE
    assert first == "t-5"
    assert after == 0


def _name(event: BaseModel) -> str:
    return str(getattr(event, "thread_id", None) or getattr(event, "role", ""))
