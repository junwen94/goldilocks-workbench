"""Output caps and the result store: a result over its cap is cut to valid JSON that fits, with a pointer to the full
result (plan, M1; D10; owner's decision 22)."""

import asyncio
import json
import logging
import random
import threading
import time
from contextlib import nullcontext
from typing import Annotated, Any, Literal

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph
from pydantic import BaseModel, ConfigDict, Field, JsonValue, RootModel

from goldilocks_workbench.budgets import estimate_tokens, load_budgets
from goldilocks_workbench.contracts import DIMENSIONLESS, ErrorEnvelope, EvidenceKind, Problem, Unit, Value
from goldilocks_workbench.dispatch import MemoryStore, adispatch, dispatch
from goldilocks_workbench.dispatch.call import envelope_content, result_content
from goldilocks_workbench.dispatch.caps import (
    DO_NOT_REPEAT,
    ELLIPSIS,
    MINIMUM_CAP,
    RUN_AGAIN,
    TOO_LARGE,
    Capped,
    cap_error,
    cap_result,
)
from goldilocks_workbench.dispatch.langchain import tool_node
from goldilocks_workbench.dispatch.store import REFERENCE
from goldilocks_workbench.registry import (
    Example,
    Form,
    Registry,
    RegistryError,
    SideEffect,
    ToolContext,
    ToolModule,
    ToolSpec,
)

FORBID = ConfigDict(extra="forbid")
REF = "result-0123456789abcdef01234567"
EV = Annotated[Value, Unit("eV")]
COUNT = Annotated[int, Unit(DIMENSIONLESS)]


def ev(number: float) -> Value:
    return Value(number=number, unit="eV", evidence=EvidenceKind.DATABASE)


class Hit(BaseModel):
    id: str
    formula: str
    energy: EV


class Search(BaseModel):
    hits: list[Hit]
    total: COUNT
    summary: str = ""


class Energies(BaseModel):
    by_site: dict[str, EV]


class Grid(BaseModel):
    mesh: tuple[COUNT, COUNT, COUNT]
    points: list[tuple[COUNT, COUNT, COUNT]] = []


class Strain(BaseModel):
    op: Literal["strain"]
    shift: EV


class Swap(BaseModel):
    op: Literal["swap"]
    note: str


class Steps(BaseModel):
    steps: list[Annotated[Strain | Swap, Field(discriminator="op")]]


class Review(BaseModel):
    gap: EV
    volume: EV
    verdict: str
    notes: list[str]
    advice: str


class Anything(BaseModel):
    data: JsonValue


def cut(model: BaseModel, cap: int, *, run_again: bool = True, reference: str | None = REF) -> tuple[Any, Capped]:
    data = model.model_dump(mode="json")
    schema = type(model).model_json_schema(mode="serialization")
    kept: list[str] = []

    def keep() -> str | None:
        kept.append("kept")
        return reference

    capped = cap_result(data, result_content(data), schema=schema, cap=cap, run_again=run_again, keep=keep)
    assert len(kept) == (1 if capped.truncated else 0)
    return data, capped


def is_part(shown: Any, whole: Any) -> bool:
    """Whether ``shown`` is ``whole`` with parts left out or cut, as the cap may: never anything new or changed."""
    if isinstance(whole, dict):
        if not isinstance(shown, dict) or not set(shown) <= set(whole):
            return False
        if whole.get("unit") is not None and "evidence" in whole:
            return shown == whole
        return all(is_part(shown[key], whole[key]) for key in shown)
    if isinstance(whole, list):
        return isinstance(shown, list) and len(shown) <= len(whole) and all(map(is_part, shown, whole))
    if isinstance(whole, str) and shown != whole:
        return (
            isinstance(shown, str)
            and shown.endswith(ELLIPSIS)
            and len(whole) > 200
            and len(shown) - 1 >= 100
            and whole.startswith(shown[:-1])
        )
    return bool(shown == whole)


def checked(data: Any, capped: Capped, cap: int) -> dict[str, Any]:
    assert estimate_tokens(capped.content) <= cap
    document: dict[str, Any] = json.loads(capped.content)
    assert set(document) == ({"result", "truncated"} if capped.truncated else {"result"})
    assert is_part(document["result"], data)
    return document


# Cutting a result


def test_a_result_within_its_cap_is_passed_on_unchanged_and_not_kept() -> None:
    data, capped = cut(Search(hits=[Hit(id="mp-1", formula="Si", energy=ev(-5.4))], total=1), 1200)
    assert capped == Capped(result_content(data))


def test_a_long_list_keeps_its_first_items_and_says_how_many() -> None:
    hits = [Hit(id=f"mp-{n}", formula=f"Si{n}O{2 * n}", energy=ev(-n / 7)) for n in range(500)]
    data, capped = cut(Search(hits=hits, total=500, summary="Silicon oxides."), 1200)
    document = checked(data, capped, 1200)
    shown = document["result"]["hits"]
    assert 5 < len(shown) < 500 and shown == data["hits"][: len(shown)]
    assert document["result"]["summary"] == "Silicon oxides." and document["result"]["total"] == 500
    assert document["truncated"] == {
        "cuts": [f"hits: the first {len(shown)} of 500 items"],
        "full_result": REF,
        "next_steps": RUN_AGAIN,
    }
    assert capped.truncated and capped.full_result == REF


def test_a_value_is_kept_whole_or_left_out_whole() -> None:
    data, capped = cut(Energies(by_site={f"site{n}": ev(n * 0.1) for n in range(400)}), 400)
    document = checked(data, capped, 400)
    shown = document["result"]["by_site"]
    assert shown and all(value == data["by_site"][key] for key, value in shown.items())
    assert list(shown) == list(data["by_site"])[: len(shown)]
    assert document["truncated"]["cuts"] == [f"by_site: the first {len(shown)} of 400 entries"]


def test_a_long_string_keeps_its_head_and_ends_with_an_ellipsis() -> None:
    summary = "The band gap is indirect. " * 800
    data, capped = cut(Search(hits=[], total=0, summary=summary), 600)
    document = checked(data, capped, 600)
    shown = document["result"]["summary"]
    assert shown.endswith(ELLIPSIS) and summary.startswith(shown[:-1]) and len(shown) > 100
    assert document["truncated"]["cuts"] == [f"summary: the first {len(shown) - 1:,} of {len(summary):,} characters"]


def test_strings_of_at_most_200_characters_are_never_cut() -> None:
    notes = [("n" * 190) + str(n) for n in range(60)]
    data, capped = cut(Review(gap=ev(1.1), volume=ev(40.0), verdict="v" * 200, notes=notes, advice="a" * 199), 400)
    document = checked(data, capped, 400)
    result = document["result"]
    assert all(note in notes for note in result.get("notes", []))
    assert result.get("verdict", "v" * 200) == "v" * 200 and result.get("advice", "a" * 199) == "a" * 199


def test_texts_are_left_out_before_numbers() -> None:
    review = Review(gap=ev(1.1), volume=ev(40.0), verdict="x" * 150, notes=["y" * 150], advice="z" * 150)
    data, capped = cut(review, 400)
    document = checked(data, capped, 400)
    assert document["result"]["gap"] == data["gap"] and document["result"]["volume"] == data["volume"]
    assert any(cut.startswith("result: left out ") for cut in document["truncated"]["cuts"])


def test_a_tuple_is_kept_whole_or_left_out_whole() -> None:
    grid = Grid(mesh=(8, 8, 8), points=[(n, n + 1, n + 2) for n in range(600)])
    data, capped = cut(grid, 300)
    document = checked(data, capped, 300)
    assert document["result"]["mesh"] == [8, 8, 8]
    assert all(len(point) == 3 for point in document["result"]["points"])


def test_a_labelled_union_is_followed_to_its_branch() -> None:
    steps = Steps(
        steps=[Strain(op="strain", shift=ev(n)) if n % 2 else Swap(op="swap", note="s" * 300) for n in range(80)]
    )
    data, capped = cut(steps, 400)
    document = checked(data, capped, 400)
    for shown, whole in zip(document["result"]["steps"], data["steps"], strict=False):
        if whole["op"] == "strain":
            assert shown == whole


def test_the_floor_is_an_empty_result_with_the_marker() -> None:
    data, capped = cut(Grid(mesh=(8, 8, 8), points=[]), MINIMUM_CAP)
    assert not capped.truncated
    data = {"data": "".join(chr(0x4E00 + n % 500) for n in range(3000))}
    capped = cap_result(
        data,
        result_content(data),
        schema={"type": "object", "properties": {"data": {}}},
        cap=MINIMUM_CAP,
        run_again=False,
        keep=lambda: "0" * 64,
    )
    document = checked(data, capped, MINIMUM_CAP)
    assert document["truncated"]["full_result"] == "0" * 64


def test_the_list_of_cuts_is_shortened_to_fit() -> None:
    data = {f"series_{n}": list(range(100)) for n in range(40)}
    schema = {"type": "object", "properties": {key: {"type": "array", "items": {"type": "integer"}} for key in data}}
    capped = cap_result(data, result_content(data), schema=schema, cap=600, run_again=True, keep=lambda: REF)
    cuts = checked(data, capped, 600)["truncated"]["cuts"]
    assert len(cuts) > 1 and cuts[-1].endswith("more cuts not listed")
    assert all(cut.startswith(("series_", "result: left out series_")) for cut in cuts[:-1])
    assert "series_0" in checked(data, capped, 600)["result"]


def test_next_steps_depend_on_the_side_effect() -> None:
    hits = Search(hits=[Hit(id=f"mp-{n}", formula="Si", energy=ev(n)) for n in range(300)], total=300)
    assert json.loads(cut(hits, 600)[1].content)["truncated"]["next_steps"] == RUN_AGAIN
    kept = json.loads(cut(hits, 600, run_again=False)[1].content)["truncated"]
    assert kept["next_steps"] == DO_NOT_REPEAT and kept["full_result"] == REF
    lost = json.loads(cut(hits, 600, run_again=False, reference=None)[1].content)["truncated"]
    assert lost["next_steps"] == DO_NOT_REPEAT and lost["full_result"] is None


def test_cutting_is_deterministic() -> None:
    hits = Search(hits=[Hit(id=f"mp-{n}", formula="Si", energy=ev(n)) for n in range(300)], total=300)
    assert cut(hits, 700)[1] == cut(hits, 700)[1]


def test_a_huge_result_is_cut_quickly() -> None:
    data = {"data": [[n * 0.001 for n in range(2000)] for _ in range(200)]}
    started = time.perf_counter()
    capped = cap_result(
        data,
        result_content(data),
        schema={"type": "object", "properties": {"data": {}}},
        cap=1200,
        run_again=True,
        keep=lambda: REF,
    )
    assert time.perf_counter() - started < 10
    checked(data, capped, 1200)


def random_json(rng: random.Random, depth: int, room: list[int]) -> Any:
    """A random JSON value of at most about ``room[0]`` nodes, deep or wide."""
    room[0] -= 1
    roll = rng.random()
    if depth <= 0 or room[0] <= 0 or roll < 0.35:
        return rng.choice(
            [
                rng.randint(-(10**6), 10**6),
                round(rng.uniform(-1e3, 1e3), rng.randint(0, 8)),
                True,
                None,
                "".join(rng.choice('abc XYZåµ\u4e00\n\t"\\0123') for _ in range(rng.choice([3, 40, 199, 201, 900]))),
            ]
        )
    if roll < 0.7:
        return [random_json(rng, depth - 1, room) for _ in range(rng.choice([0, 1, 2, 5, 30, 300]))]
    return {f"key {n}µ": random_json(rng, depth - 1, room) for n in range(rng.choice([0, 1, 3, 12, 80]))}


@pytest.mark.parametrize("seed", range(120))
def test_any_result_is_cut_to_valid_json_that_fits_and_shows_only_what_it_had(seed: int) -> None:
    rng = random.Random(seed)
    data = {
        "data": random_json(rng, 4, [3000]),
        "values": {f"v{n}": ev(n).model_dump(mode="json") for n in range(rng.randint(0, 30))},
    }
    schema = {
        "type": "object",
        "properties": {"data": {}, "values": {"type": "object", "additionalProperties": {"$ref": "#/$defs/Value"}}},
        "$defs": {"Value": Value.model_json_schema(mode="serialization")},
    }
    cap = rng.choice([MINIMUM_CAP, 300, 600, 1200])
    capped = cap_result(data, result_content(data), schema=schema, cap=cap, run_again=bool(seed % 2), keep=lambda: REF)
    checked(data, capped, cap)


class Failed(BaseModel):
    reason: str


class Done(BaseModel):
    energy: EV


class Outcomes(BaseModel):
    outcomes: list[Failed | Done]


class Note(BaseModel):
    text: str


class Gap(BaseModel):
    gap: Annotated[Note | Value, Unit("eV")]


@pytest.mark.parametrize("cap", range(MINIMUM_CAP, 420, 3))
def test_a_value_in_a_union_without_a_label_is_never_cut_inside(cap: int) -> None:
    outcomes = Outcomes(outcomes=[Failed(reason="r" * 40) if n % 3 == 0 else Done(energy=ev(-n)) for n in range(30)])
    checked(*cut(outcomes, cap), cap)
    checked(*cut(Gap(gap=ev(1.12)), cap), cap)


class Row(BaseModel):
    a: COUNT
    b: COUNT
    c: COUNT
    d: COUNT
    e: COUNT
    f: COUNT
    g: COUNT


class Rows(BaseModel):
    rows: list[Row]
    ids: list[str]


def test_a_later_small_field_is_kept_however_long_the_list_before_it() -> None:
    rows = Rows(rows=[Row(a=n, b=n, c=n, d=n, e=n, f=n, g=n) for n in range(5000)], ids=["mp-1", "mp-2", "mp-3"])
    data, capped = cut(rows, 1200)
    document = checked(data, capped, 1200)
    assert document["result"]["ids"] == ["mp-1", "mp-2", "mp-3"]
    assert document["truncated"]["cuts"] == [f"rows: the first {len(document['result']['rows'])} of 5,000 items"]


class Tree(BaseModel):
    label: str = ""
    kids: list["Tree"] = []


def test_a_deeply_nested_result_is_cut_like_any_other() -> None:
    tree = Tree(label="leaf " * 300)
    for depth in range(200):
        tree = Tree(label=f"level {depth}", kids=[tree])
    data, capped = cut(tree, 1200)
    checked(data, capped, 1200)


def test_many_small_fields_are_left_out_quickly() -> None:
    data = {f"field_{n}": f"value {n}" for n in range(3000)}
    schema = {"type": "object", "properties": {key: {"type": "string"} for key in data}}
    started = time.perf_counter()
    capped = cap_result(data, result_content(data), schema=schema, cap=600, run_again=True, keep=lambda: REF)
    assert time.perf_counter() - started < 10
    shown = list(checked(data, capped, 600)["result"])
    assert shown and "field_2999" not in shown and shown == [key for key in data if key in shown]


# Errors over the cap


def test_an_error_within_its_cap_is_unchanged() -> None:
    envelope = ErrorEnvelope(
        kind="invalid_arguments", retriable=True, problems=(Problem(field="x", problem="no"),), next_steps="Fix."
    )
    assert envelope_content(envelope) == json.dumps(envelope.to_message(), ensure_ascii=False, separators=(",", ":"))


def test_an_error_over_its_cap_keeps_its_first_problems_and_counts_the_rest() -> None:
    problems = tuple(Problem(field=f"field_{n}", problem=f"unknown field; did you mean name_{n}?") for n in range(200))
    envelope = ErrorEnvelope(kind="invalid_arguments", retriable=True, problems=problems, next_steps="Fix the fields.")
    content = envelope_content(envelope, 600)
    error = json.loads(content)["error"]
    assert estimate_tokens(content) <= 600
    shown = len(error["problems"])
    assert 0 < shown < 200 and error["problems_not_shown"] == 200 - shown
    assert error["problems"] == [p.model_dump() for p in problems[:shown]] and error["next_steps"] == "Fix the fields."


def test_an_error_s_long_message_and_next_steps_are_cut() -> None:
    message = {"error": {"kind": "tool_error", "retriable": False, "next_steps": "n" * 9000, "message": "m" * 9000}}
    content = cap_error(message, 300)
    error = json.loads(content)["error"]
    assert estimate_tokens(content) <= 300 and "message" not in error and error["next_steps"].endswith(ELLIPSIS)
    message["error"]["next_steps"] = "Stop."
    error = json.loads(cap_error(message, 300))["error"]
    assert error["message"].endswith(ELLIPSIS) and error["next_steps"] == "Stop."


def test_an_error_that_cannot_be_cut_to_fit_is_replaced() -> None:
    message = {"error": {"kind": "k" * 3000, "retriable": False, "next_steps": "Stop."}}
    assert cap_error(message, MINIMUM_CAP) == json.dumps(TOO_LARGE, separators=(",", ":"))


# The registry and budgets.toml


def test_budgets_toml_s_cap_is_above_the_floor() -> None:
    assert load_budgets().tool_results.output_cap >= MINIMUM_CAP


def make(name: str, result: Any, **changes: Any) -> ToolSpec:
    class Query(BaseModel):
        model_config = FORBID
        formula: str

    fields: dict[str, Any] = {
        "id": f"demo:{name}",
        "version": "1.0.0",
        "summary": "A tool for the tests.",
        "input_model": Query,
        "return_model": type(result),
        "run": lambda args, context: result,
        "examples": (Example(args={"formula": "Si"}, shows="a formula"),),
    } | changes
    return ToolSpec(**fields)


SMALL = Search(hits=[], total=0)
BIG = Search(hits=[Hit(id=f"mp-{n}", formula="SiO2", energy=ev(-n / 3)) for n in range(400)], total=400)


def test_a_tool_s_cap_lies_between_the_floor_and_budgets_toml_s() -> None:
    assert make("small", SMALL).output_cap == load_budgets().tool_results.output_cap
    assert make("small", SMALL, output_cap_tokens=MINIMUM_CAP).output_cap == MINIMUM_CAP
    for wrong in (0, MINIMUM_CAP - 1, load_budgets().tool_results.output_cap + 1):
        with pytest.raises(RegistryError, match="the output cap is not between"):
            make("small", SMALL, output_cap_tokens=wrong)


def test_only_a_read_only_tool_may_be_called_again_for_what_was_cut() -> None:
    assert make("small", SMALL, side_effect=SideEffect.READ_ONLY).runs_again_safely
    assert not any(
        make("small", SMALL, side_effect=s).runs_again_safely for s in SideEffect if s is not SideEffect.READ_ONLY
    )


class Allowing(BaseModel):
    model_config = ConfigDict(extra="allow")
    count: COUNT


def test_a_result_is_an_object_with_declared_fields_only() -> None:
    with pytest.raises(RegistryError, match="not a JSON object with fields"):
        make("root", RootModel[list[str]](["a"]))
    with pytest.raises(RegistryError, match="extra='allow'"):
        make("allowing", Allowing(count=1))
    with pytest.raises(TypeError, match="a result is a JSON object"):
        cap_result([1] * 2000, result_content([1] * 2000), schema={}, cap=300, run_again=True, keep=lambda: REF)  # type: ignore[arg-type]


# The dispatch path, its store and the tool node

CONTEXT = ToolContext(tool_call_id="call_1")


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_the_dispatch_path_cuts_a_result_and_keeps_it_whole(asynchronous: bool) -> None:
    store = MemoryStore()
    tool = make("big", BIG, side_effect=SideEffect.READ_ONLY)
    if asynchronous:
        outcome = asyncio.run(adispatch(tool, {"formula": "Si"}, CONTEXT, store=store))
    else:
        outcome = dispatch(tool, {"formula": "Si"}, CONTEXT, store=store)
    assert outcome.truncated and outcome.result == BIG and estimate_tokens(outcome.content) <= 1200
    assert outcome.full_result is not None and REFERENCE.fullmatch(outcome.full_result)
    assert store.get(outcome.full_result) == result_content(BIG.model_dump(mode="json"))
    assert outcome.message["truncated"]["full_result"] == outcome.full_result
    again = dispatch(tool, {"formula": "Si"}, CONTEXT, store=store)
    assert again.full_result == outcome.full_result and again.content == outcome.content


def test_a_result_within_its_cap_is_not_kept() -> None:
    store = MemoryStore()
    outcome = dispatch(make("small", SMALL), {"formula": "Si"}, CONTEXT, store=store)
    assert (
        not outcome.truncated
        and outcome.full_result is None
        and outcome.content == '{"result":{"hits":[],"total":0,"summary":""}}'
    )
    assert not store._kept


class BrokenStore:
    def __init__(self, answer: object) -> None:
        self.answer = answer

    def put(self, tool_id: str, content: str) -> str:
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer  # type: ignore[return-value]

    def get(self, reference: str) -> str | None:
        return None


@pytest.mark.parametrize(
    "store",
    [BrokenStore(OSError("disk /home/user/secret full")), BrokenStore("not a reference!"), BrokenStore("x" * 65)],
)
def test_without_a_working_store_the_result_is_still_cut_and_says_it_was_not_kept(
    store: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        outcome = dispatch(make("big", BIG, side_effect=SideEffect.SANDBOX), {"formula": "Si"}, CONTEXT, store=store)
    assert outcome.truncated and outcome.full_result is None and estimate_tokens(outcome.content) <= 1200
    assert outcome.message["truncated"] == {
        **outcome.message["truncated"],
        "full_result": None,
        "next_steps": DO_NOT_REPEAT,
    }
    assert "secret" not in caplog.text


def test_a_refusal_fits_budgets_toml_s_cap_and_shows_problems_whatever_the_tool_s_cap() -> None:
    arguments = {"formula": "Si"} | {f"wrong_{n}": n for n in range(300)}
    outcome = dispatch(make("small", SMALL, output_cap_tokens=MINIMUM_CAP), arguments, CONTEXT, store=MemoryStore())
    error = outcome.message["error"]
    assert estimate_tokens(outcome.content) <= load_budgets().tool_results.output_cap
    assert error["problems"] and error["problems_not_shown"] == 300 - len(error["problems"])
    assert outcome.error is not None and len(outcome.error.problems) == 300


def test_the_tool_node_answers_with_the_cut_result() -> None:
    store = MemoryStore()
    registry = Registry(
        [ToolModule("demo", "Demo", "goldilocks-workbench", frozenset(Form), (make("big", BIG),), offline=nullcontext)]
    )
    builder = StateGraph(MessagesState)
    builder.add_node("tools", tool_node(registry, store))
    builder.add_edge(START, "tools")
    asking = AIMessage("", tool_calls=[{"name": "demo_big", "args": {"formula": "Si"}, "id": "call_3"}])
    last = builder.compile().invoke({"messages": [asking]})["messages"][-1]
    assert isinstance(last, ToolMessage) and last.status == "success" and estimate_tokens(str(last.content)) <= 1200
    marker = json.loads(str(last.content))["truncated"]
    assert store.get(marker["full_result"]) is not None and marker["next_steps"] == DO_NOT_REPEAT


# The memory store


def test_the_memory_store_names_content_by_its_digest_and_forgets_the_oldest() -> None:
    store = MemoryStore(capacity=2)
    first = store.put("demo:a", '{"result":1}')
    assert REFERENCE.fullmatch(first) and store.put("demo:a", '{"result":1}') == first
    assert store.put("demo:b", '{"result":1}') != first
    store.put("demo:a", '{"result":2}')
    assert store.get(first) is None and store.get("result-unknown") is None
    with pytest.raises(ValueError, match="at least one"):
        MemoryStore(capacity=0)


def test_the_memory_store_keeps_text_with_lone_surrogates() -> None:
    store = MemoryStore()
    assert store.get(store.put("demo:a", '{"result":"\ud800"}')) == '{"result":"\ud800"}'


def test_the_memory_store_is_safe_across_threads() -> None:
    store = MemoryStore(capacity=50)
    references: list[str] = []

    def put_many(start: int) -> None:
        for n in range(start, start + 200):
            references.append(store.put("demo:a", str(n)))

    threads = [threading.Thread(target=put_many, args=(n * 200,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(references)) == 800 and len(store._kept) == 50
