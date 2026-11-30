"""Per-form offering, module limits, the catalogue and profiles, generated from the registry (plan, M1; D6, D10,
D27; ada D6)."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from typing import Annotated, Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.budgets import load_budgets
from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
from goldilocks_workbench.dispatch import Dispatcher, MemoryStore, Outcome
from goldilocks_workbench.dispatch.langchain import RegistryTool, langchain_tools, tool_node
from goldilocks_workbench.registry import (
    Availability,
    Example,
    Form,
    Recipe,
    Registry,
    RegistryError,
    SideEffect,
    ToolContext,
    ToolModule,
    ToolSpec,
    catalogue,
    catalogue_line,
    interface,
    interfaces_text,
)
from goldilocks_workbench.registry.profile import Profile

FORBID = ConfigDict(extra="forbid")
ALL = frozenset(Form)


class Query(BaseModel):
    model_config = FORBID
    formula: str


class Seen(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]
    form: str
    max_atoms: Annotated[int, Unit(DIMENSIONLESS)]


def echo(args: Query, context: ToolContext) -> Seen:
    """Returns what the call was told: its form and its ``max_atoms`` limit."""
    max_atoms = context.limits.get("max_atoms", -1)
    return Seen(
        count=len(args.formula), form=str(context.form), max_atoms=max_atoms if isinstance(max_atoms, int) else -1
    )


def tool(name: str, summary: str = "Look a formula up.", **changes: Any) -> ToolSpec:
    fields: dict[str, Any] = {
        "id": name,
        "version": "1.0.0",
        "summary": summary,
        "input_model": Query,
        "return_model": Seen,
        "run": echo,
        "examples": (Example(args={"formula": "Si"}, shows="a formula"),),
        "side_effect": SideEffect.READ_ONLY,
    } | changes
    return ToolSpec(**fields)


def module(name: str, *tools: ToolSpec, forms: frozenset[Form] = ALL, **changes: Any) -> ToolModule:
    return ToolModule(name, name.title(), "goldilocks-workbench", forms, tools, **({"offline": nullcontext} | changes))


# Which forms offer a tool


def test_a_tool_may_be_offered_by_fewer_forms_than_its_module() -> None:
    bundle = tool("dft:bundle", forms=frozenset({Form.CHAT}))
    dft = module("dft", tool("dft:review"), bundle)
    registry = Registry([dft])
    assert [t.id for t in registry.for_form(Form.CHAT).tools] == ["dft:review", "dft:bundle"]
    assert [t.id for t in registry.for_form(Form.AGENT).tools] == ["dft:review"]
    assert dft.forms_of(bundle) == {Form.CHAT}


def test_a_module_that_offers_a_form_no_tool_is_left_out_of_that_form() -> None:
    only_chat = module("dft", tool("dft:bundle", forms=frozenset({Form.CHAT})))
    assert Registry([only_chat]).for_form(Form.ADA).modules == ()


def test_a_tool_cannot_name_a_form_its_module_does_not_offer_or_no_form() -> None:
    with pytest.raises(RegistryError, match="names ada, which does not offer its module"):
        module("dft", tool("dft:review", forms=frozenset({Form.ADA})), forms=frozenset({Form.CHAT}))
    with pytest.raises(RegistryError, match="names no form"):
        tool("dft:review", forms=frozenset())


def test_a_sandbox_tool_never_sits_in_a_package_the_light_forms_import_whatever_its_forms() -> None:
    script = tool("files:script", side_effect=SideEffect.SANDBOX, forms=frozenset({Form.AGENT}))
    with pytest.raises(RegistryError, match="ada and chat import every module of goldilocks-workbench"):
        module("files", tool("files:read"), script)
    with pytest.raises(RegistryError, match="ada and chat import every module of goldilocks-workbench"):
        module("files", tool("files:read"), script, forms=frozenset({Form.AGENT}))
    agent_only = ToolModule(
        "files", "Files", "goldilocks-agent", frozenset({Form.AGENT}), (tool("files:read"), script), offline=nullcontext
    )
    assert agent_only.forms_of(script) == {Form.AGENT}


def test_the_forms_a_tool_names_change_its_content_hash() -> None:
    assert tool("dft:review").content_hash != tool("dft:review", forms=frozenset({Form.CHAT})).content_hash


# Limits a form sets on a module


def test_a_module_sets_limits_per_form_as_json_values_kept_frozen_all_the_way_down() -> None:
    given = {"max_atoms": 500, "max_seconds": 30, "tasks": ["scf", "relax"], "per_task": {"scf": {"cores": 4}}}
    builder = module("builder", tool("builder:supercell"), limits={Form.CHAT: given})
    given["tasks"].append("phonons")  # type: ignore[attr-defined]
    held = builder.limits[Form.CHAT]
    assert held["tasks"] == ("scf", "relax") and held["per_task"]["scf"]["cores"] == 4
    with pytest.raises(TypeError):
        held["max_atoms"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        held["per_task"]["scf"]["cores"] = 64


def test_a_call_cannot_change_the_limits_the_next_call_sees() -> None:
    def greedy(args: Query, context: ToolContext) -> Seen:
        try:
            context.limits["max_atoms"] = 10**9  # type: ignore[index]
        except TypeError:
            pass
        return echo(args, context)

    builder = module("builder", tool("builder:supercell", run=greedy), limits={Form.CHAT: {"max_atoms": 5}})
    [chat] = langchain_tools(Registry([builder]), MemoryStore(), form=Form.CHAT)
    first, second = (json.loads(chat.invoke({"formula": "Si"}))["result"]["max_atoms"] for _ in range(2))
    assert first == second == 5


@pytest.mark.parametrize(
    ("limits", "problem"),
    [
        ({Form.ADA: {"max_atoms": 1}}, "sets limits for ada, which does not offer it"),
        ({Form.CHAT: {"Max-Atoms": 1}}, "is not lower-case letters"),
        ({Form.CHAT: {"max_atoms": object()}}, "are not JSON values"),
        ({Form.CHAT: {"max_atoms": float("nan")}}, "are not JSON values"),
        ({Form.CHAT: {"nested": {1: 2}}}, "are not JSON values"),
        ({Form.CHAT: [("max_atoms", 1)]}, "are not a mapping from name to value"),
    ],
)
def test_a_module_s_limits_name_its_forms_and_hold_json_values(limits: dict[Form, Any], problem: str) -> None:
    with pytest.raises(RegistryError, match=problem):
        module("builder", tool("builder:supercell"), forms=frozenset({Form.CHAT, Form.AGENT}), limits=limits)


def test_a_call_is_told_its_form_and_the_limits_that_form_sets() -> None:
    builder = module("builder", tool("builder:supercell"), limits={Form.CHAT: {"max_atoms": 500}})
    registry, store = Registry([builder]), MemoryStore()
    chat = langchain_tools(registry, store, form=Form.CHAT)
    agent = langchain_tools(registry, store, form=Form.AGENT)
    assert json.loads(chat[0].invoke({"formula": "Si"}))["result"] == {"count": 2, "form": "chat", "max_atoms": 500}
    assert json.loads(agent[0].invoke({"formula": "Si"}))["result"] == {"count": 2, "form": "agent", "max_atoms": -1}
    plain = RegistryTool(builder.tools[0], store)
    assert json.loads(plain.invoke({"formula": "Si"}))["result"]["form"] == "None"


def test_the_dispatcher_tells_a_call_the_limits_its_form_sets_whatever_limits_the_caller_gives() -> None:
    builder = module("builder", tool("builder:supercell"), limits={Form.CHAT: {"max_atoms": 500}})
    registry = Registry([builder])
    chat, agent = (Dispatcher(registry.for_form(form), MemoryStore()) for form in (Form.CHAT, Form.AGENT))
    seen = chat.call("builder_supercell", {"formula": "Si"}, ToolContext("c1", form=Form.CHAT))
    assert isinstance(seen, Outcome) and seen.result == Seen(count=2, form="chat", max_atoms=500)
    later = asyncio.run(
        chat.acall("builder_supercell", {"formula": "Si"}, ToolContext("c2", form=Form.CHAT, limits={"max_atoms": 9}))
    )
    assert isinstance(later, Outcome) and later.result == Seen(count=2, form="chat", max_atoms=500)
    unlimited = agent.call("builder_supercell", {"formula": "Si"}, ToolContext("c3", form=Form.AGENT))
    assert isinstance(unlimited, Outcome) and unlimited.result == Seen(count=2, form="agent", max_atoms=-1)


def test_a_tool_node_for_a_form_runs_only_that_form_s_tools_with_its_limits() -> None:
    dft = module(
        "dft",
        tool("dft:review"),
        tool("dft:bundle", forms=frozenset({Form.CHAT})),
        limits={Form.CHAT: {"max_atoms": 64}},
    )
    builder = StateGraph(MessagesState)
    builder.add_node("tools", tool_node(Registry([dft]), MemoryStore(), form=Form.AGENT))
    builder.add_edge(START, "tools")
    graph = builder.compile()
    calls = [
        {"name": "dft_review", "args": {"formula": "Si"}, "id": "c1"},
        {"name": "dft_bundle", "args": {"formula": "Si"}, "id": "c2"},
    ]
    messages = graph.invoke({"messages": [AIMessage("", tool_calls=calls)]})["messages"]
    answers = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    assert json.loads(str(answers["c1"].content))["result"]["form"] == "agent"
    assert answers["c2"].status == "error" and "unknown_tool" in str(answers["c2"].content)


# The catalogue and the interfaces


def test_a_catalogue_line_is_the_name_the_model_calls_and_the_summary() -> None:
    assert catalogue_line(tool("databases:search", "Search structure databases by formula.")) == (
        "databases_search: Search structure databases by formula."
    )


def test_the_catalogue_lists_recipes_first_then_tools_in_the_registry_s_order() -> None:
    registry = Registry([module("databases", tool("databases:search")), module("dft", tool("dft:review"))])
    recipes = [Recipe("recipe_one_material", "Task 1: one material start to finish.")]
    assert catalogue(registry, recipes) == (
        "recipe_one_material: Task 1: one material start to finish.\n"
        "databases_search: Look a formula up.\ndft_review: Look a formula up."
    )


def test_at_run_time_the_catalogue_leaves_out_what_cannot_run_here() -> None:
    def broken() -> Availability:
        raise RuntimeError("no network")

    down = tool("databases:search", availability=lambda: Availability(False, "Materials Project needs a key"))
    registry = Registry([module("databases", down, tool("databases:get", availability=broken), tool("databases:list"))])
    assert catalogue(registry, available_only=True) == "databases_list: Look a formula up."
    assert len(catalogue(registry).splitlines()) == 3


def test_a_recipe_is_named_as_a_recipe_with_a_one_line_summary_and_no_tool_s_name() -> None:
    with pytest.raises(ValueError, match="one non-empty line"):
        Recipe("recipe_x", "two\nlines")
    with pytest.raises(ValueError, match="one non-empty line"):
        Recipe("recipe_x", "a carriage\rreturn")
    with pytest.raises(ValueError, match="'recipe_'"):
        Recipe("one_material", "Task 1.")
    registry = Registry([module("recipe", tool("recipe:one"))])
    with pytest.raises(ValueError, match="a recipe and a tool share a name: recipe_one"):
        catalogue(registry, [Recipe("recipe_one", "Task 1.")])


def test_a_summary_is_one_line_by_every_reading() -> None:
    for summary in ("two\nlines", "a\rreturn", "a\u2028separator", "", "  "):
        with pytest.raises(RegistryError, match="the summary is not one non-empty line"):
            tool("dft:review", summary)


def test_step_two_shows_the_chosen_tools_interfaces() -> None:
    search = tool("databases:search")
    assert interface(search) == {
        "name": "databases_search",
        "id": "databases:search",
        "summary": "Look a formula up.",
        "input": search.input_schema,
        "returns": search.return_schema,
    }
    lines = interfaces_text([search, tool("dft:review")]).splitlines()
    assert [json.loads(line)["name"] for line in lines] == ["databases_search", "dft_review"]


# Profiles


def test_a_profile_holds_what_its_form_offers() -> None:
    submit = tool("slurm:submit", side_effect=SideEffect.SUBMITS_TO_CLUSTER)
    slurm = ToolModule("slurm", "Slurm", "goldilocks-ada", frozenset({Form.ADA}), (submit,), offline=nullcontext)
    builder = module("builder", tool("builder:supercell"), limits={Form.CHAT: {"max_atoms": 500}})
    everything = Registry([builder, slurm])
    chat, ada = Profile(Form.CHAT, everything), Profile(Form.ADA, everything)
    assert [t.id for t in chat.tools] == ["builder:supercell"]
    assert [t.id for t in ada.tools] == ["builder:supercell", "slurm:submit"]
    assert chat.limits(builder.tools[0]) == {"max_atoms": 500} and ada.limits(builder.tools[0]) == {}
    assert chat.asks_first == frozenset() and ada.asks_first == {"slurm_submit"}
    assert ada.asks_first <= {t.name for t in langchain_tools(ada.registry, MemoryStore(), form=Form.ADA)}
    assert ada.catalogue == "builder_supercell: Look a formula up.\nslurm_submit: Look a formula up."
    assert chat.tool_calls_per_turn == load_budgets().light_agent.tool_calls_per_turn == 6
    assert Profile(Form.AGENT, everything).tool_calls_per_turn is None
