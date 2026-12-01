"""The pause and card protocol's parts (plan, M2): typed pauses, cards, the strict check of answers, rejections from
text; and the notifier's delivery by owner."""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime

import pytest
from langgraph.types import Interrupt
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.pauses.protocol import (
    CHOOSE,
    CONFIRM,
    AnswerRefused,
    ChoosePayload,
    ConfirmPayload,
    Option,
    PauseCard,
    PauseKind,
    PauseKinds,
    UntypedPause,
    card,
    check_answer,
    pause,
    rejection,
)
from goldilocks_workbench.server.notify import QUEUE_SIZE, ModelHealthEvent, Notifier, RunStateEvent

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
    bad_answers: list[object] = ["a", None, [], {"choice": True}, {"choice": "a", "feedback": "x" * 32_001}]
    bad_answers.append({"choice": float("nan")})
    for bad in bad_answers:
        with pytest.raises(AnswerRefused):
            check_answer(shown, bad, KINDS)


def test_a_confirmation_takes_arguments_with_edit_only() -> None:
    value = {"kind": "confirm", "payload": ConfirmPayload(title="Submit 3 jobs", editable=True).model_dump(mode="json")}
    shown = card(pending(value), KINDS)
    assert check_answer(shown, {"decision": "approve"}, KINDS)["decision"] == "approve"
    assert check_answer(shown, {"decision": "edit", "arguments": {"jobs": 2}}, KINDS)["arguments"] == {"jobs": 2}
    for bad in ({"decision": "edit"}, {"decision": "approve", "arguments": {}}, {"decision": "maybe"}):
        with pytest.raises(AnswerRefused):
            check_answer(shown, bad, KINDS)


def test_an_answer_is_checked_against_its_payload() -> None:
    chosen = card(pending(choose_value()), KINDS)
    with pytest.raises(AnswerRefused, match="not one of the options"):
        check_answer(chosen, {"choice": "mp-9999"}, KINDS)
    with pytest.raises(AnswerRefused):
        check_answer(chosen, {"choice": ""}, KINDS)
    fixed = card(pending({"kind": "confirm", "payload": {"title": "Run it"}}), KINDS)
    with pytest.raises(AnswerRefused, match="cannot be edited"):
        check_answer(fixed, {"decision": "edit", "arguments": {"jobs": 9}}, KINDS)
    assert check_answer(fixed, {"decision": "approve"}, KINDS)["decision"] == "approve"


def test_text_rejects_each_kind_with_feedback() -> None:
    chosen = card(pending(choose_value()), KINDS)
    assert rejection(chosen, "the rocksalt one", KINDS) == {"choice": None, "feedback": "the rocksalt one"}
    confirm = card(pending({"kind": "confirm", "payload": {"title": "Run it"}}), KINDS)
    assert rejection(confirm, "not now", KINDS) == {"decision": "reject", "arguments": None, "feedback": "not now"}
    assert len(rejection(confirm, "x" * 32_000, KINDS)["feedback"]) == 32_000  # never cut
    with pytest.raises(AnswerRefused):
        rejection(confirm, "x" * 32_001, KINDS)


class Rating(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    stars: tuple[int, ...]


def test_a_kind_that_cannot_be_rejected_refuses_text() -> None:
    rate = PauseKind("rate", Rating, Rating)
    kinds = KINDS.with_kinds([rate])
    shown = card(pending({"kind": "rate", "payload": {"stars": [1, 2]}}), kinds)
    with pytest.raises(AnswerRefused) as refused:
        rejection(shown, "no", kinds)
    assert refused.value.rejectable is False
    with pytest.raises(ValueError, match="already known"):
        kinds.with_kinds([rate])


def test_an_answer_with_a_tuple_passes_the_check_and_reaches_the_paused_node() -> None:
    """The server checks on the JSON, where an array fits a tuple; the node gets the same answer back from pause(),
    not a second check in Python mode that refuses the array."""
    from typing import Any as AnyType

    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import START, StateGraph
    from langgraph.types import Command
    from typing_extensions import TypedDict

    rate = PauseKind("rate", Rating, Rating)
    kinds = KINDS.with_kinds([rate])

    class State(TypedDict, total=False):
        stars: tuple[int, ...]

    def ask(state: State) -> State:
        answer = pause(rate, Rating(stars=(1, 2, 3)))
        return {"stars": answer.stars}

    builder = StateGraph(State)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    graph = builder.compile(checkpointer=InMemorySaver())
    config: AnyType = {"configurable": {"thread_id": "t"}}
    graph.invoke({}, config)
    [waiting] = graph.get_state(config).interrupts
    shown = card(waiting, kinds)
    assert shown.answer_schema["properties"]["stars"]["type"] == "array"
    resumed = graph.invoke(Command(resume={waiting.id: check_answer(shown, {"stars": [5, 4]}, kinds)}), config)
    assert resumed["stars"] == (5, 4)


def test_a_kind_can_show_and_answer_a_pause_another_library_makes() -> None:
    """As the light agent's kind for human-in-the-loop will (ada plan, A1): recognise the library's value, and turn
    the checked answer into what the library expects."""

    class Approval(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        tool: str

    class Decision(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        approve: bool

    approval = PauseKind(
        "approval",
        Approval,
        Decision,
        reject=lambda text: Decision(approve=False),
        recognise=lambda value: {"tool": value["action"]} if isinstance(value, dict) and "action" in value else None,
        resume=lambda answer: {"decisions": [{"type": "approve" if answer.approve else "reject"}]},  # type: ignore[attr-defined]
    )
    kinds = KINDS.with_kinds([approval])
    shown = card(pending({"action": "submit", "config": {}}), kinds)
    assert (shown.kind, shown.payload) == ("approval", {"tool": "submit"})
    assert check_answer(shown, {"approve": True}, kinds) == {"decisions": [{"type": "approve"}]}
    assert rejection(shown, "no", kinds) == {"decisions": [{"type": "reject"}]}
    with pytest.raises(UntypedPause):
        card(pending({"something": "else"}), kinds)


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


def test_conversations_refuse_text_at_a_card_that_cannot_be_rejected_and_fail_on_a_later_untyped_pause() -> None:
    from typing import Any as AnyType

    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import START, StateGraph
    from langgraph.types import interrupt
    from typing_extensions import TypedDict

    from goldilocks_workbench.models import ModelHealth
    from goldilocks_workbench.server.conversations import Conversations

    rate = PauseKind("rate", Rating, Rating)

    class State(TypedDict, total=False):
        stars: tuple[int, ...]

    def ask(state: State) -> State:
        answer = pause(rate, Rating(stars=(1,)))
        interrupt("an untyped value")  # a second pause no kind knows
        return {"stars": answer.stars}

    builder = StateGraph(State)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    graph = builder.compile(checkpointer=InMemorySaver())
    talk = Conversations(
        graph, kinds=KINDS.with_kinds([rate]), notifier=Notifier(), health=ModelHealth(), probe=lambda role: True
    )

    async def frames(stream: AnyType) -> list[dict[str, AnyType]]:
        return [frame.model_dump(mode="json") async for frame in stream]

    async def go() -> tuple[list[dict[str, AnyType]], ...]:
        await graph.ainvoke({}, {"configurable": {"thread_id": "t"}})
        typed = await frames(talk.turn("me", "t", "no thanks"))
        [waiting] = (await graph.aget_state({"configurable": {"thread_id": "t"}})).interrupts
        answered = await frames(talk.answer("me", "t", waiting.id, {"stars": [3]}))
        stuck = await frames(talk.turn("me", "t", "hello?"))
        return typed, answered, stuck

    typed, answered, stuck = asyncio.run(go())
    assert [(f["type"], f.get("reason") or f.get("status")) for f in typed] == [
        ("refused", "cannot_reject"),
        ("end", "refused"),
    ]
    assert [(f["type"], f.get("kind") or f.get("status")) for f in answered] == [
        ("error", "UntypedPause"),
        ("end", "failed"),
    ]
    assert stuck[0]["reason"] == "untyped_pause"


def test_the_pause_card_kept_the_frames_configuration_when_it_moved() -> None:
    """PauseCard left server/frames.py for pauses/protocol.py (changes/2026-11-30-layering/plan.md, decision 2) with the
    frames' configuration, not the protocol's strict one: a card is sent to the page as it was."""
    assert dict(PauseCard.model_config) == {"extra": "forbid", "frozen": True}
