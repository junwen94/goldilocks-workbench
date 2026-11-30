"""Registry entries, side-effect classes, modules and the registry (plan, M1; D6, D10; hook 14)."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Annotated, Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from goldilocks_workbench.contracts import DIMENSIONLESS, Unit, Value
from goldilocks_workbench.registry import (
    Availability,
    Example,
    Form,
    Origin,
    Registry,
    RegistryError,
    SideEffect,
    ToolContext,
    ToolModule,
    ToolSpec,
)

FORBID = ConfigDict(extra="forbid")


class Args(BaseModel):
    model_config = FORBID
    formula: str
    limit: Annotated[int, Unit(DIMENSIONLESS)] = Field(default=5, ge=1)


class Found(BaseModel):
    energy_above_hull: Annotated[Value, Unit("eV/atom")]
    grid: Annotated[list[int], Unit(DIMENSIONLESS)]


def run(args: Args, context: ToolContext) -> Found:
    raise NotImplementedError


def make(tool_id: str = "databases:search", **changes: Any) -> ToolSpec:
    fields: dict[str, Any] = {
        "id": tool_id,
        "version": "1.0.0",
        "summary": "Search structure databases by formula.",
        "input_model": Args,
        "return_model": Found,
        "run": run,
        "examples": (Example(args={"formula": "GaAs"}, shows="a search by formula"),),
    }
    return ToolSpec(**(fields | changes))


def module(name: str = "databases", tools: tuple[ToolSpec, ...] | None = None, **changes: Any) -> ToolModule:
    fields: dict[str, Any] = {
        "name": name,
        "title": "Find in Databases",
        "package": "goldilocks-workbench",
        "forms": frozenset(Form),
        "tools": tools if tools is not None else (make(f"{name}:search"),),
        "offline": nullcontext,
    }
    return ToolModule(**(fields | changes))


def problems_of(**changes: Any) -> tuple[str, ...]:
    with pytest.raises(RegistryError) as raised:
        make(**changes)
    return raised.value.problems


def has(problems: tuple[str, ...], text: str) -> bool:
    return any(text in problem for problem in problems)


def schema_problems_of(field_type: Any, *, role: str = "result") -> tuple[str, ...]:
    """The schema problems of a model with one field of this type, as the input or the result."""
    model = type("M", (BaseModel,), {"__annotations__": {"x": field_type}, "model_config": FORBID})
    changes: dict[str, Any] = {"return_model": model}
    if role == "input":
        changes = {"input_model": model, "examples": (Example(args={}, shows="no arguments"),)}
    try:
        make(**changes)
    except RegistryError as error:
        return tuple(problem for problem in error.problems if "example" not in problem)
    return ()


# Registry entries


def test_a_tool_that_declares_no_class_gets_undeclared() -> None:
    assert make().side_effect is SideEffect.UNDECLARED


def test_a_valid_entry_has_its_source_name_model_name_and_availability() -> None:
    tool = make()
    assert (tool.source, tool.name, tool.model_name) == ("databases", "search", "databases_search")
    assert tool.availability().available
    assert tool.input_schema["additionalProperties"] is False


def test_an_unavailable_tool_says_why() -> None:
    with pytest.raises(ValueError, match="says why"):
        Availability(available=False)


@pytest.mark.parametrize(
    "tool_id", ["search", "Databases:search", "databases:", "databases:search:all", "data-bases:search"]
)
def test_the_id_is_source_and_name(tool_id: str) -> None:
    assert has(problems_of(tool_id=tool_id), "is not 'source:name'")


def test_the_model_name_fits_model_apis() -> None:
    assert has(problems_of(tool_id="databases:" + "x" * 60), "longer than 64 characters")


def test_version_summary_cap_and_tags_are_checked() -> None:
    assert has(problems_of(version="1.0"), "MAJOR.MINOR.PATCH")
    assert has(problems_of(summary="Search.\nMore."), "one non-empty line")
    assert has(problems_of(output_cap_tokens=0), "the output cap is not between")
    assert has(problems_of(tags=("Bulk",)), "tag 'Bulk'")
    assert has(problems_of(tags=("bulk", "bulk")), "given twice")


def test_the_input_model_and_every_object_in_it_refuse_unknown_keys() -> None:
    class Lax(BaseModel):
        formula: str

    class Smearing(BaseModel):
        kind: str = "gaussian"

    class Nested(BaseModel):
        model_config = FORBID
        smearing: Smearing

    assert has(problems_of(input_model=Lax), "the input does not refuse unknown keys")
    nested = problems_of(input_model=Nested, examples=(Example(args={"smearing": {}}, shows="defaults"),))
    assert has(nested, "input field smearing does not refuse unknown keys")


def test_input_and_return_must_be_pydantic_models() -> None:
    assert has(problems_of(input_model=dict), "the input model is not a Pydantic model")
    assert has(problems_of(return_model=dict), "the result model is not a Pydantic model")


def test_a_tool_needs_examples_with_valid_arguments() -> None:
    assert has(problems_of(examples=()), "no examples")
    bad = Example(args={"formula": "GaAs", "limit": 0}, shows="a limit of zero")
    assert has(problems_of(examples=(bad,)), "example 1 (a limit of zero) is not valid: limit:")


def test_examples_pass_the_same_check_as_a_live_call() -> None:
    assert make(examples=(Example(args={"formula": "GaAs", "limit": "5"}, shows="a limit sent as text"),))
    wrong = Example(args={"query": "GaAs"}, shows="a wrong name")
    expected = "example 1 (a wrong name) is not valid: query: unknown argument; formula: required argument missing"
    assert has(problems_of(examples=(wrong,)), expected)


def test_a_hint_in_the_input_that_can_never_fire_is_refused() -> None:
    from goldilocks_workbench.contracts.hints import ValueHints

    class Kind(StrEnum):
        GAUSSIAN = "gaussian"

    class Hinted(BaseModel):
        model_config = FORBID
        kind: Annotated[Kind, ValueHints({"cold": "marzari-vanderbilt"})] = Kind.GAUSSIAN

    found = problems_of(input_model=Hinted, examples=(Example(args={}, shows="the default"),))
    assert has(found, "input field kind: the value hint names 'marzari-vanderbilt', which is not an allowed value")


def test_examples_are_checked_as_the_json_the_model_sends() -> None:
    class Kind(StrEnum):
        GAUSSIAN = "gaussian"

    class Strict(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        kind: Kind

    assert make(input_model=Strict, examples=(Example(args={"kind": "gaussian"}, shows="an enum as text"),))


def test_an_error_in_a_model_becomes_a_problem_and_the_others_are_still_reported() -> None:
    class Buggy(BaseModel):
        model_config = FORBID
        formula: str

        @field_validator("formula")
        @classmethod
        def _fails(cls, value: str) -> str:
            raise TypeError("validator bug")

    class NoSchema(BaseModel):
        call_back: Callable[[], None]

    found = problems_of(input_model=Buggy, return_model=NoSchema, version="x")
    assert has(found, "example 1 (a search by formula) raised TypeError: validator bug")
    assert has(found, "the result schema cannot be made")
    assert has(found, "is not MAJOR.MINOR.PATCH")


def test_every_problem_is_reported_at_once() -> None:
    assert len(problems_of(version="1", summary="", examples=(), tags=("X",))) == 4


# Units (D10): every number and every Value has a declared unit


class Level(IntEnum):
    LOW = 1


class Leaf(BaseModel):
    model_config = FORBID
    height: float


class Tree(BaseModel):
    model_config = FORBID
    size: Annotated[int, Unit(DIMENSIONLESS)]
    children: list[Tree] = []


class Cat(BaseModel):
    model_config = FORBID
    kind: Literal["cat"]
    weight: float


class Dog(BaseModel):
    model_config = FORBID
    kind: Literal["dog"]
    weight: Annotated[float, Unit("kg")]


Element = Annotated[str, StringConstraints(pattern=r"^[A-Z][a-z]?$")]


@pytest.mark.parametrize(
    ("field_type", "expected"),
    [
        (float, "result field x is a number with no unit"),
        (list[int], "result field x[] is a number with no unit"),
        (dict[str, float], "result field x[] is a number with no unit"),
        (dict[Element, float], "result field x[] is a number with no unit"),
        (tuple[Annotated[float, Unit("eV")], float], "result field x[1] is a number with no unit"),
        (Literal[0, "auto"], "result field x is a number with no unit"),
        (Level, "result field x is a number with no unit"),
        (Leaf, "result field x.height is a number with no unit"),
        (Annotated[Cat | Dog, Field(discriminator="kind")], "result field x.weight is a number with no unit"),
        (Value, "result field x is a Value with no unit"),
        (list[Value], "result field x[] is a Value with no unit"),
        (Decimal, "result field x is a number with no unit"),
    ],
)
def test_a_number_or_value_without_a_unit_is_refused(field_type: Any, expected: str) -> None:
    found = schema_problems_of(field_type)
    assert has(found, expected), found


@pytest.mark.parametrize(
    "field_type",
    [
        Annotated[float, Unit(DIMENSIONLESS)],
        Annotated[Decimal, Unit(DIMENSIONLESS)],
        Annotated[Value, Unit("eV")],
        Annotated[Value, Unit("eV")] | None,
        Annotated[list[Value], Unit("eV")],
        Annotated[dict[Element, int], Unit(DIMENSIONLESS)],
        Literal["auto", "manual"],
        Literal[True, "auto"],
        bool,
        Tree,
    ],
)
def test_declared_units_texts_booleans_and_recursive_models_pass(field_type: Any) -> None:
    assert schema_problems_of(field_type) == ()


@pytest.mark.parametrize(
    ("field_type", "path", "unit"),
    [
        (Annotated[float, Unit("Ry")], "x", "Ry"),
        (Annotated[list[float], Unit("eV")], "x[]", "eV"),
        (Annotated[dict[Element, float], Unit("uB")], "x[]", "uB"),
        (Annotated[Decimal, Unit("eV")], "x", "eV"),
    ],
)
def test_a_result_number_with_a_unit_other_than_1_must_be_a_value(field_type: Any, path: str, unit: str) -> None:
    expected = f"result field {path} is a number in {unit}; a result with a unit other than 1 is a Value"
    assert schema_problems_of(field_type) == (f"databases:search: {expected}",)
    assert schema_problems_of(field_type, role="input") == ()


@pytest.mark.parametrize(
    "field_type",
    [
        Annotated[float, Unit("h", operational=True)],
        Annotated[list[float], Unit("core-hour", operational=True)],
        Annotated[dict[str, int], Unit("MB", operational=True)] | None,
    ],
)
def test_an_operational_result_may_stay_a_plain_number_with_its_unit(field_type: Any) -> None:
    assert schema_problems_of(field_type) == ()


class Job(BaseModel):
    model_config = FORBID
    energy: float


@pytest.mark.parametrize(
    ("field_type", "expected"),
    [
        (Annotated[Job, Unit("h", operational=True)], "result field x.energy is a number with no unit"),
        (
            Annotated[list[Annotated[float, Unit("eV")]], Unit("h", operational=True)],
            "result field x[] is a number in eV; a result with a unit other than 1 is a Value",
        ),
    ],
)
def test_the_operational_mark_covers_neither_a_model_s_fields_nor_an_inner_unit(field_type: Any, expected: str) -> None:
    found = schema_problems_of(field_type)
    assert has(found, expected), found


class Fox(BaseModel):
    model_config = FORBID
    tail: Annotated[float, Unit("cm")]


@pytest.mark.parametrize(
    ("field_type", "refused"),
    [
        (Cat | Fox, True),
        (Cat | str, True),
        (list[Cat | Fox], True),
        (Annotated[Cat | Dog, Field(discriminator="kind")], False),
        (Annotated[Cat | Dog, Field(discriminator="kind")] | None, False),
        (Cat | None, False),
        (Annotated[int, Unit(DIMENSIONLESS)] | str, False),
    ],
)
def test_a_choice_between_objects_in_the_arguments_must_be_labelled(field_type: Any, refused: bool) -> None:
    found = has(schema_problems_of(field_type, role="input"), "is a choice between objects with no label")
    assert found is refused


def test_a_choice_between_objects_in_a_result_needs_no_label() -> None:
    assert not has(schema_problems_of(Cat | Fox), "no label")


def test_a_value_argument_needs_a_unit_too() -> None:
    assert has(schema_problems_of(Value, role="input"), "input field x is a Value with no unit")


@pytest.mark.parametrize("order", ["with unit first", "without unit first"])
def test_a_shared_definition_is_checked_wherever_it_lacks_a_unit(order: str) -> None:
    with_unit = Annotated[Level, Unit(DIMENSIONLESS)]
    fields = {"a": with_unit, "b": Level} if order == "with unit first" else {"b": Level, "a": with_unit}
    model = type("M", (BaseModel,), {"__annotations__": fields})
    with pytest.raises(RegistryError, match=re.escape("result field b is a number with no unit")):
        make(return_model=model)


# Content hash and identity


def test_the_content_hash_is_stable_and_follows_the_content() -> None:
    class MoreArgs(Args):
        sort: str = "energy"

    tool = make()
    assert tool.content_hash == make().content_hash
    others = [
        make(version="1.1.0"),
        replace(tool, side_effect=SideEffect.READ_ONLY),
        make(summary="Search databases."),
        make(examples=(Example(args={"formula": "Si"}, shows="silicon"),)),
        make(input_model=MoreArgs),
    ]
    assert len({tool.content_hash, *(other.content_hash for other in others)}) == 1 + len(others)


def test_entries_and_modules_compare_and_hash_by_identity() -> None:
    a, b = make(), make()
    assert a != b and len({a, b}) == 2
    assert len({module(), module()}) == 2


# Modules and the registry


def test_a_module_s_tools_carry_its_name_and_it_belongs_to_this_repository() -> None:
    with pytest.raises(RegistryError, match=re.escape("databases:search is not named 'dft:...'")):
        module("dft", tools=(make("databases:search"),))
    with pytest.raises(RegistryError, match="not a package of this repository"):
        module(package="some-plugin")


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"name": "Data-bases", "tools": (make(),)}, "the name is not lower-case"),
        ({"title": "  "}, "the title is empty"),
        ({"forms": frozenset()}, "no form offers it"),
        ({"tools": ()}, "it has no tools"),
        ({"tools": (make(), make())}, "databases:search is given twice"),
    ],
)
def test_a_module_s_name_title_forms_and_tools_are_checked(changes: dict[str, Any], expected: str) -> None:
    with pytest.raises(RegistryError, match=re.escape(expected)):
        module(**changes)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"package": "goldilocks-agent", "forms": frozenset({Form.CHAT})}, "chat cannot import goldilocks-agent"),
        ({"package": "goldilocks-ada", "forms": frozenset(Form)}, "agent and chat cannot import goldilocks-ada"),
        (
            {"forms": frozenset({Form.CHAT}), "tools": (make(side_effect=SideEffect.SANDBOX),)},
            "databases:search is sandbox, and ada and chat import every module of goldilocks-workbench: the light "
            "forms offer no sandbox tool",
        ),
        (
            {"tools": (make(side_effect=SideEffect.SUBMITS_LOCAL_MLIP_JOB),)},
            "databases:search is submits_local_mlip_job, and ada and chat import every module of "
            "goldilocks-workbench: local MLIP jobs",
        ),
        (
            {
                "package": "goldilocks-ada",
                "forms": frozenset({Form.ADA}),
                "tools": (make(side_effect=SideEffect.SANDBOX),),
            },
            "databases:search is sandbox, and ada imports every module of goldilocks-ada: the light forms",
        ),
    ],
)
def test_a_module_is_offered_only_by_forms_that_can_import_and_run_it(changes: dict[str, Any], expected: str) -> None:
    with pytest.raises(RegistryError, match=re.escape(expected)):
        module(**changes)


@pytest.mark.parametrize("side_effect", [SideEffect.SANDBOX, SideEffect.SUBMITS_LOCAL_MLIP_JOB])
def test_a_shared_module_holds_no_sandbox_or_local_mlip_tool_even_if_only_the_agent_offers_it(
    side_effect: SideEffect,
) -> None:
    with pytest.raises(RegistryError, match="ada and chat import every module of goldilocks-workbench"):
        module(forms=frozenset({Form.AGENT}), tools=(make(side_effect=side_effect),))


@pytest.mark.parametrize("side_effect", [SideEffect.SANDBOX, SideEffect.SUBMITS_LOCAL_MLIP_JOB])
def test_the_agent_s_modules_may_hold_sandbox_and_local_mlip_tools(side_effect: SideEffect) -> None:
    tool = make(side_effect=side_effect)
    assert module(package="goldilocks-agent", forms=frozenset({Form.AGENT}), tools=(tool,)).tools == (tool,)


def test_every_tool_module_is_official() -> None:
    assert module().origin is Origin.OFFICIAL


def test_the_registry_refuses_duplicate_modules_and_model_names() -> None:
    with pytest.raises(RegistryError, match="two modules are named 'databases'"):
        Registry([module(), module()])
    a = module("a_b", tools=(make("a_b:c"),))
    b = module("a", tools=(make("a:b_c"),))
    with pytest.raises(RegistryError, match="share the model name 'a_b_c'"):
        Registry([a, b])


def test_an_unknown_id_is_refused_with_the_closest_one() -> None:
    registry = Registry([module()])
    assert registry.get("databases:search").name == "search"
    with pytest.raises(RegistryError, match="did you mean databases:search"):
        registry.get("databases:serch")


def test_each_form_gets_the_modules_that_offer_it() -> None:
    registry = Registry([module(), module("aiida", package="goldilocks-agent", forms=frozenset({Form.AGENT}))])
    assert [m.name for m in registry.for_form(Form.CHAT).modules] == ["databases"]
    assert [m.name for m in registry.for_form(Form.AGENT).modules] == ["databases", "aiida"]
    assert registry.module_of("aiida:search").package == "goldilocks-agent"
    assert [t.id for t in registry.for_form(Form.ADA).tools] == ["databases:search"]
