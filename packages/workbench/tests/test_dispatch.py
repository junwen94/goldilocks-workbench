"""The dispatch path: every way a call ends, and the LangChain tool in a real LangGraph tool node (plan, M1; D10)."""

import asyncio
import gc
import json
import logging
import math
import threading
import warnings
from collections.abc import Callable
from contextlib import nullcontext
from typing import Annotated, Any, Self

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool as langchain_tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, computed_field, field_serializer, model_validator

from goldilocks_workbench.contracts import DIMENSIONLESS, ErrorEnvelope, ToolFailure, Unit
from goldilocks_workbench.dispatch import Dispatcher, MemoryStore, Outcome, adispatch, dispatch, unknown_tool
from goldilocks_workbench.dispatch.langchain import RegistryTool, guards, langchain_tools, tool_node
from goldilocks_workbench.registry import Availability, Example, Form, Registry, ToolContext, ToolModule, ToolSpec

FORBID = ConfigDict(extra="forbid")
CALLS: list[str] = []
SECRET = "https://api.example/?key=secret-123 did not answer"


class Query(BaseModel):
    model_config = FORBID
    formula: str


class PickyQuery(Query):
    @model_validator(mode="after")
    def _listed(self) -> Self:
        # Raises KeyError for a formula it does not list, as a careless validator would.
        {"Si": 1}[self.formula]
        return self


class Found(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]


class FoundMore(Found):
    internal_path: str = "/home/user/run-42"


class Choice(BaseModel):
    pick: str


class Picky(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]

    @model_validator(mode="before")
    @classmethod
    def _needs_n(cls, data: dict[str, Any]) -> dict[str, Any]:
        # Raises KeyError, as a careless validator would.
        data["n"]
        return data


class Leaky(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]

    @field_serializer("count")
    def _boom(self, value: int) -> int:
        raise RuntimeError(SECRET)


class Wall(BaseModel):
    seconds: Annotated[float, Unit("s", operational=True)]


class Aliased(BaseModel):
    n_sites: Annotated[int, Unit(DIMENSIONLESS)] = Field(alias="nSites")


class WrittenAs(BaseModel):
    n_sites: Annotated[int, Unit(DIMENSIONLESS)] = Field(serialization_alias="nSites")


class Labelled(BaseModel):
    model_config = FORBID
    count: Annotated[int, Unit(DIMENSIONLESS)]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def label(self) -> str:
        return f"{self.count} sites"


def make(name: str, run: Callable[..., object], **changes: Any) -> ToolSpec:
    fields: dict[str, Any] = {
        "id": f"demo:{name}",
        "version": "1.0.0",
        "summary": "A tool for the tests.",
        "input_model": Query,
        "return_model": Found,
        "run": run,
        "examples": (Example(args={"formula": "GaAs"}, shows="a formula"),),
    } | changes
    return ToolSpec(**fields)


def count(args: Query, context: ToolContext) -> Found:
    CALLS.append(f"count {context.tool_call_id}")
    return Found(count=len(args.formula))


def fails(args: Query, context: ToolContext) -> Found:
    CALLS.append("fails")
    raise ToolFailure(ErrorEnvelope(kind="upstream_error", retriable=True, message="No answer.", next_steps="Wait."))


LIMIT = ErrorEnvelope(
    kind="limit_exceeded", retriable=False, message="900 atoms; the limit is 500.", next_steps="Ask less."
)


def crashes(args: Query, context: ToolContext) -> Found:
    CALLS.append("crashes")
    raise RuntimeError(SECRET)


def builds_bad(args: Query, context: ToolContext) -> Found:
    CALLS.append("builds_bad")
    return Found(count="many")  # type: ignore[arg-type]


def pauses(args: Query, context: ToolContext) -> Found:
    CALLS.append("before")
    answer = interrupt({"question": f"which {args.formula}?"})
    CALLS.append("after")
    return Found(count=len(str(answer)))


async def pauses_later(args: Query, context: ToolContext) -> Found:
    CALLS.append("before")
    answer = interrupt({"question": f"which {args.formula}?"})
    CALLS.append("after")
    return Found(count=len(str(answer)))


def asks_typed(args: Query, context: ToolContext) -> Found:
    answer = interrupt("pick one", response_schema=Choice)
    return Found(count=len(answer.pick if isinstance(answer, Choice) else answer["pick"]))


async def counts_later(args: Query, context: ToolContext) -> Found:
    await asyncio.sleep(0)
    CALLS.append(f"later {context.tool_call_id}")
    return Found(count=len(args.formula))


def raise_interrupt(args: Query, context: ToolContext) -> Found:
    raise GraphInterrupt(())


def leaky_availability() -> Availability:
    raise RuntimeError(SECRET)


TOOLS = {
    "count": make("count", count),
    "fails": make("fails", fails),
    "limit": make("limit", lambda a, c: LIMIT),
    "none": make("none", lambda a, c: None),
    "wrong": make("wrong", lambda a, c: {"count": "many"}),
    "other": make("other", lambda a, c: Choice(pick="x")),
    "dict": make("dict", lambda a, c: {"count": 3}),
    "crashes": make("crashes", crashes),
    "builds_bad": make("builds_bad", builds_bad),
    "picky": make("picky", lambda a, c: {"count": 1}, return_model=Picky),
    "picky_input": make(
        "picky_input",
        count,
        input_model=PickyQuery,
        examples=(Example(args={"formula": "Si"}, shows="a listed formula, so the registry takes it"),),
    ),
    "leaky": make("leaky", lambda a, c: Leaky(count=1), return_model=Leaky),
    "nan": make("nan", lambda a, c: Wall(seconds=math.nan), return_model=Wall),
    "subclass": make("subclass", lambda a, c: FoundMore(count=2)),
    "constructed": make("constructed", lambda a, c: Found.model_construct(count="many")),
    "later": make("later", counts_later),
    "deferred": make("deferred", lambda a, c: counts_later(a, c)),
    "closed": make("closed", count, availability=lambda: Availability(False, "Needs a Materials Project key.")),
    "broken": make("broken", count, availability=leaky_availability),
    "bubbles": make("bubbles", raise_interrupt),
}
CONTEXT = ToolContext(tool_call_id="call_1")
STORE = MemoryStore()
FAILURES = [
    ("fails", "upstream_error", True),
    ("limit", "limit_exceeded", False),
    ("none", "no_result", False),
    ("wrong", "invalid_result", False),
    ("other", "invalid_result", False),
    ("crashes", "tool_error", False),
    ("builds_bad", "tool_error", False),
    ("picky", "invalid_result", False),
    ("picky_input", "tool_error", False),
    ("leaky", "invalid_result", False),
    ("nan", "invalid_result", False),
    ("constructed", "invalid_result", False),
]


@pytest.fixture(autouse=True)
def _fresh_calls() -> None:
    CALLS.clear()


def error_of(outcome: Outcome) -> ErrorEnvelope:
    assert outcome.error is not None and outcome.result is None
    return outcome.error


def run_both(tool: ToolSpec, arguments: object) -> list[Outcome]:
    """The outcome of the same call on the synchronous and on the asynchronous path."""
    return [
        dispatch(tool, arguments, CONTEXT, store=STORE),
        asyncio.run(adispatch(tool, arguments, CONTEXT, store=STORE)),
    ]


# Every way a call ends, on both paths


def test_a_good_call_runs_once_and_answers_with_its_result() -> None:
    for outcome in run_both(TOOLS["count"], {"formula": "GaAs"}):
        assert outcome.result == Found(count=4) and outcome.message == {"result": {"count": 4}}
        assert outcome.content == '{"result":{"count":4}}'
    assert CALLS == ["count call_1", "count call_1"]


def test_a_synchronous_callable_may_return_an_awaitable_on_both_paths() -> None:
    for outcome in run_both(TOOLS["deferred"], {"formula": "GaAs"}):
        assert outcome.result == Found(count=4)
    assert CALLS == ["later call_1", "later call_1"]


def test_refused_arguments_never_reach_the_tool() -> None:
    for outcome in run_both(TOOLS["count"], {"formul": "GaAs"}):
        error = error_of(outcome)
        assert error.kind == "invalid_arguments" and error.retriable
        assert error.next_steps == "Call demo_count again with corrected arguments."
        assert [p.problem for p in error.problems] == [
            "unknown argument; did you mean formula?",
            "required argument missing",
        ]
    assert CALLS == []


def test_an_unavailable_tool_says_why_and_does_not_run() -> None:
    for outcome in run_both(TOOLS["closed"], {"formula": "GaAs"}):
        error = error_of(outcome)
        assert (error.kind, error.retriable, error.message) == ("unavailable", False, "Needs a Materials Project key.")
    assert CALLS == []


def test_a_failing_availability_check_names_no_text(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        outcomes = run_both(TOOLS["broken"], {"formula": "GaAs"})
    for outcome in outcomes:
        assert error_of(outcome).message == "The tool's availability could not be checked."
        assert "secret-123" not in outcome.content
    assert "secret-123" not in caplog.text and "availability check of demo:broken raised RuntimeError" in caplog.text
    assert CALLS == []


@pytest.mark.parametrize(("tool", "kind", "retriable"), FAILURES, ids=[f[0] for f in FAILURES])
def test_every_failure_becomes_one_envelope_on_both_paths(tool: str, kind: str, retriable: bool) -> None:
    for outcome in run_both(TOOLS[tool], {"formula": "GaAs"}):
        error = error_of(outcome)
        assert (error.kind, error.retriable) == (kind, retriable)
        assert json.loads(outcome.content) == {"error": error.model_dump(mode="json", exclude_none=True)}
    assert len(CALLS) in (0, 2)


def test_a_returned_error_envelope_is_passed_on_as_it_is() -> None:
    assert error_of(dispatch(TOOLS["limit"], {"formula": "GaAs"}, CONTEXT, store=STORE)) is LIMIT


def test_a_result_is_always_validated_against_the_declared_model() -> None:
    assert dispatch(TOOLS["dict"], {"formula": "GaAs"}, CONTEXT, store=STORE).result == Found(count=3)
    sub = dispatch(TOOLS["subclass"], {"formula": "GaAs"}, CONTEXT, store=STORE)
    assert type(sub.result) is Found and sub.content == '{"result":{"count":2}}'


def test_a_result_is_read_by_alias_and_name_and_written_as_its_schema_shows_it() -> None:
    cases: list[tuple[type[BaseModel], object, str]] = [
        (Aliased, Aliased(nSites=3), '{"result":{"nSites":3}}'),
        (Aliased, {"n_sites": 3}, '{"result":{"nSites":3}}'),
        (WrittenAs, WrittenAs(n_sites=3), '{"result":{"nSites":3}}'),
        (Labelled, Labelled(count=3), '{"result":{"count":3,"label":"3 sites"}}'),
    ]
    for model, answer, content in cases:
        spec = make(model.__name__.lower(), lambda a, c, answer=answer: answer, return_model=model)
        outcome = dispatch(spec, {"formula": "GaAs"}, CONTEXT, store=STORE)
        assert outcome.content == content
        assert set(outcome.message["result"]) <= set(spec.return_schema["properties"])


def test_an_input_model_that_raises_is_answered_with_its_type_only(caplog: pytest.LogCaptureFixture) -> None:
    arguments = {"formula": "secret-123"}
    tool = RegistryTool(TOOLS["picky_input"], STORE)
    with caplog.at_level(logging.WARNING):
        outcomes = run_both(TOOLS["picky_input"], arguments)
        answers = [
            tool.invoke(call("demo_picky_input", arguments)),
            asyncio.run(tool.ainvoke(call("demo_picky_input", arguments))),
        ]
    for outcome in outcomes:
        assert error_of(outcome).message == "Checking the arguments failed with KeyError."
    for answer in answers:
        assert isinstance(answer, ToolMessage) and answer.status == "error"
        assert json.loads(str(answer.content))["error"]["kind"] == "tool_error"
    assert (
        "secret-123" not in caplog.text and "checking the arguments of demo:picky_input raised KeyError" in caplog.text
    )
    assert CALLS == []


def test_no_exception_text_reaches_the_model_or_the_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        outcomes = [
            *run_both(TOOLS["crashes"], {"formula": "GaAs"}),
            dispatch(TOOLS["leaky"], {"formula": "GaAs"}, CONTEXT, store=STORE),
        ]
    assert error_of(outcomes[0]).message == "The tool failed with RuntimeError."
    assert all("secret-123" not in o.content for o in outcomes) and "secret-123" not in caplog.text
    assert "demo:crashes raised RuntimeError" in caplog.text


def test_langgraph_s_interrupt_and_cancellation_pass_through() -> None:
    with pytest.raises(GraphInterrupt):
        dispatch(TOOLS["bubbles"], {"formula": "GaAs"}, CONTEXT, store=STORE)
    with pytest.raises(GraphInterrupt):
        asyncio.run(adispatch(TOOLS["bubbles"], {"formula": "GaAs"}, CONTEXT, store=STORE))

    async def cancelled(args: Query, context: ToolContext) -> Found:
        raise asyncio.CancelledError

    def interrupted(args: Query, context: ToolContext) -> Found:
        raise KeyboardInterrupt

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(adispatch(make("cancelled", cancelled), {"formula": "GaAs"}, CONTEXT, store=STORE))
    with pytest.raises(KeyboardInterrupt):
        dispatch(make("interrupted", interrupted), {"formula": "GaAs"}, CONTEXT, store=STORE)


def test_an_async_tool_runs_on_its_own_loop_on_the_sync_path_unless_a_loop_is_running() -> None:
    assert dispatch(TOOLS["later"], {"formula": "GaAs"}, CONTEXT, store=STORE).result == Found(count=4)

    async def from_a_loop() -> Outcome:
        return dispatch(TOOLS["later"], {"formula": "GaAs"}, CONTEXT, store=STORE)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        error = error_of(asyncio.run(from_a_loop()))
        gc.collect()
    assert error.kind == "tool_error" and "running loop" in (error.message or "")
    assert not [w for w in caught if "never awaited" in str(w.message)]


def test_on_the_async_path_synchronous_tools_and_availability_checks_run_in_worker_threads_side_by_side() -> None:
    # On the event loop, the first to wait would block the others, and the barrier would break.
    checked, ran = threading.Barrier(3, timeout=5), threading.Barrier(3, timeout=5)
    threads: list[str] = []

    def checks() -> Availability:
        threads.append(threading.current_thread().name)
        checked.wait()
        return Availability(True)

    def waits(args: Query, context: ToolContext) -> Found:
        threads.append(threading.current_thread().name)
        ran.wait()
        return Found(count=1)

    tool = make("waits", waits, availability=checks)

    async def three() -> list[Outcome]:
        return await asyncio.gather(*(adispatch(tool, {"formula": "x"}, CONTEXT, store=STORE) for _ in range(3)))

    assert all(o.result == Found(count=1) for o in asyncio.run(three()))
    assert len(threads) == 6 and threading.main_thread().name not in threads


def test_an_outcome_holds_exactly_one_of_result_and_error() -> None:
    with pytest.raises(ValueError, match="not both or neither"):
        Outcome(TOOLS["count"], "{}")
    with pytest.raises(ValueError, match="not both or neither"):
        Outcome(TOOLS["count"], "{}", result=Found(count=1), error=LIMIT)


def test_the_dispatcher_finds_tools_by_model_name_never_by_an_alias() -> None:
    registry = Registry(
        [
            ToolModule(
                "demo",
                "Demo",
                "goldilocks-workbench",
                frozenset(Form),
                (TOOLS["count"], TOOLS["later"]),
                offline=nullcontext,
            )
        ]
    )
    dispatcher = Dispatcher(registry, STORE)
    good = dispatcher.call("demo_count", {"formula": "Si"}, CONTEXT)
    assert isinstance(good, Outcome) and good.result == Found(count=2)
    later = asyncio.run(dispatcher.acall("demo_later", {"formula": "Si"}, CONTEXT))
    assert isinstance(later, Outcome) and later.result == Found(count=2)
    unknown = asyncio.run(dispatcher.acall("demo_cuont", {"formula": "Si"}, CONTEXT))
    assert isinstance(unknown, ErrorEnvelope) and unknown.kind == "unknown_tool" and unknown.retriable
    assert unknown.problems[0].problem == "no tool is called 'demo_cuont' here; did you mean demo_count?"
    for alias in ("DEMO_COUNT", "demo:count", "demo count"):
        assert isinstance(dispatcher.find(alias), ErrorEnvelope)
    far = dispatcher.find("zzz")
    assert isinstance(far, ErrorEnvelope) and "did you mean" not in far.problems[0].problem


def test_an_unknown_tool_is_pointed_only_to_a_name_as_close_as_an_argument_s_must_be() -> None:
    known = ["dft_scf", "dft_summary", "demo_count"]
    assert "did you mean demo_count?" in unknown_tool("DEMO_COUNT", known).problems[0].problem
    for far in ("dft_bands", "dft_submit"):
        assert "did you mean" not in unknown_tool(far, known).problems[0].problem


# The LangChain tool


def call(name: str, args: dict[str, Any], call_id: str = "call_7") -> dict[str, Any]:
    return {"type": "tool_call", "name": name, "args": args, "id": call_id}


def test_a_tool_call_gets_a_tool_message_with_its_id_name_and_status() -> None:
    good = RegistryTool(TOOLS["count"], STORE).invoke(call("demo_count", {"formula": "GaAs"}))
    assert isinstance(good, ToolMessage)
    assert (good.tool_call_id, good.name, good.status, good.content) == (
        "call_7",
        "demo_count",
        "success",
        '{"result":{"count":4}}',
    )
    assert CALLS == ["count call_7"]
    for bad in (
        RegistryTool(TOOLS["fails"], STORE).invoke(call("demo_fails", {"formula": "GaAs"})),
        asyncio.run(RegistryTool(TOOLS["fails"], STORE).ainvoke(call("demo_fails", {"formula": "GaAs"}))),
    ):
        assert isinstance(bad, ToolMessage) and bad.status == "error" and bad.tool_call_id == "call_7"
        assert json.loads(str(bad.content))["error"]["kind"] == "upstream_error"


def test_without_a_tool_call_the_answer_is_the_content() -> None:
    assert RegistryTool(TOOLS["count"], STORE).invoke({"formula": "GaAs"}) == '{"result":{"count":4}}'


def test_the_model_cannot_pass_langchain_s_own_names_as_arguments() -> None:
    sneaky = {"formula": "GaAs", "self": "x", "tool_call_id": "x", "config": {}, "run_manager": "x", "callbacks": "y"}
    tool = RegistryTool(TOOLS["count"], STORE)
    for answer in (tool.invoke(call("demo_count", sneaky)), asyncio.run(tool.ainvoke(call("demo_count", sneaky)))):
        assert isinstance(answer, ToolMessage) and answer.status == "error"
        problems = json.loads(str(answer.content))["error"]["problems"]
        assert {p["field"] for p in problems} == {"self", "tool_call_id", "config", "run_manager", "callbacks"}
    assert CALLS == []


def test_the_model_is_shown_the_registry_s_schema_and_summary_and_nothing_is_changed() -> None:
    spec = make("schema", count)
    before = (json.dumps(spec.input_schema, sort_keys=True), spec.content_hash)
    schema = RegistryTool(spec, STORE).tool_call_schema
    assert isinstance(schema, dict)
    shown = dict(schema)
    assert shown.pop("description") == "A tool for the tests." and shown == spec.input_schema
    assert (json.dumps(spec.input_schema, sort_keys=True), spec.content_hash) == before


def test_concurrent_async_calls_keep_their_own_ids() -> None:
    tool = RegistryTool(TOOLS["later"], STORE)

    async def run_all() -> list[Any]:
        return await asyncio.gather(*(tool.ainvoke(call("demo_later", {"formula": "GaAs"}, f"c{i}")) for i in range(3)))

    assert [a.tool_call_id for a in asyncio.run(run_all())] == ["c0", "c1", "c2"]
    assert sorted(CALLS) == ["later c0", "later c1", "later c2"]


def test_langchain_tools_wraps_every_tool_of_a_registry() -> None:
    registry = Registry(
        [
            ToolModule(
                "demo",
                "Demo",
                "goldilocks-workbench",
                frozenset(Form),
                (TOOLS["count"], TOOLS["later"]),
                offline=nullcontext,
            )
        ]
    )
    assert [t.name for t in langchain_tools(registry, STORE)] == ["demo_count", "demo_later"]


# A real tool node, synchronous and asynchronous: pauses, resumes, typed answers, unknown names, foreign tools


def registry_of(*specs: ToolSpec) -> Registry:
    return Registry([ToolModule("demo", "Demo", "goldilocks-workbench", frozenset(Form), specs, offline=nullcontext)])


def graph_of(node: Any) -> Any:
    builder = StateGraph(MessagesState)
    builder.add_node("tools", node)
    builder.add_edge(START, "tools")
    return builder.compile(checkpointer=InMemorySaver())


def asking(name: str) -> dict[str, Any]:
    return {"messages": [AIMessage("", tool_calls=[{"name": name, "args": {"formula": "GaAs"}, "id": "call_9"}])]}


def drive(graph: Any, value: Any, thread: str, asynchronous: bool) -> Any:
    config = {"configurable": {"thread_id": thread}}
    return asyncio.run(graph.ainvoke(value, config)) if asynchronous else graph.invoke(value, config)


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("pause", [pauses, pauses_later], ids=["sync-tool", "async-tool"])
def test_a_pause_inside_a_tool_reaches_the_graph_and_resumes(asynchronous: bool, pause: Callable[..., object]) -> None:
    graph = graph_of(tool_node(registry_of(make("pauses", pause)), STORE))
    first = drive(graph, asking("demo_pauses"), "t1", asynchronous)
    assert first["__interrupt__"][0].value == {"question": "which GaAs?"}
    last = drive(graph, Command(resume="abc"), "t1", asynchronous)["messages"][-1]
    assert isinstance(last, ToolMessage) and last.tool_call_id == "call_9" and last.content == '{"result":{"count":3}}'
    assert CALLS == ["before", "before", "after"]


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_a_wrong_answer_to_a_typed_pause_keeps_the_pause(asynchronous: bool) -> None:
    graph = graph_of(tool_node(registry_of(make("asks", asks_typed)), STORE))
    drive(graph, asking("demo_asks"), "t2", asynchronous)
    with pytest.raises(ValidationError):
        drive(graph, Command(resume={"wrong": 1}), "t2", asynchronous)
    assert graph.get_state({"configurable": {"thread_id": "t2"}}).next == ("tools",)
    done = drive(graph, Command(resume={"pick": "mp-2"}), "t2", asynchronous)
    assert done["messages"][-1].content == '{"result":{"count":4}}'


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_the_guard_answers_an_unknown_tool_with_the_envelope(asynchronous: bool) -> None:
    graph = graph_of(tool_node(registry_of(TOOLS["count"]), STORE))
    last = drive(graph, asking("demo_cuont"), "t3", asynchronous)["messages"][-1]
    assert isinstance(last, ToolMessage) and last.status == "error" and last.tool_call_id == "call_9"
    error = json.loads(str(last.content))["error"]
    assert error["kind"] == "unknown_tool" and "did you mean demo_count?" in error["problems"][0]["problem"]


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_the_guard_turns_a_foreign_tool_s_exception_into_the_envelope(
    asynchronous: bool, caplog: pytest.LogCaptureFixture
) -> None:
    @langchain_tool
    def foreign(formula: str) -> str:
        """A tool that is not a registry tool."""
        raise RuntimeError(SECRET)

    sync_guard, async_guard = guards(["foreign"])
    graph = graph_of(ToolNode([foreign], wrap_tool_call=sync_guard, awrap_tool_call=async_guard))
    with caplog.at_level(logging.WARNING):
        last = drive(graph, asking("foreign"), "t4", asynchronous)["messages"][-1]
    assert isinstance(last, ToolMessage) and last.status == "error"
    assert json.loads(str(last.content))["error"]["message"] == "The tool failed with RuntimeError."
    assert "secret-123" not in str(last.content) and "secret-123" not in caplog.text
