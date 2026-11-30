"""Examples and stand-ins at registration (plan, M1; D10): an example may expect a refusal, answer pauses and run in a
form; a module whose tools have effects brings stand-ins for the offline gate."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Annotated, Any

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
from goldilocks_workbench.registry import Example, Form, RegistryError, SideEffect, ToolContext, ToolModule, ToolSpec
from goldilocks_workbench.registry.registry import NEED_STAND_INS
from goldilocks_workbench.registry.spec import PATH_FAILURES


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formula: str


class Found(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]


def run(args: Query, context: ToolContext) -> Found:
    return Found(count=1)


def tool(*examples: Example, **changes: Any) -> ToolSpec:
    fields: dict[str, Any] = {
        "id": "demo:look",
        "version": "1.0.0",
        "summary": "A tool for the tests.",
        "input_model": Query,
        "return_model": Found,
        "run": run,
        "examples": examples or (Example(args={"formula": "Si"}, shows="a formula"),),
        "side_effect": SideEffect.READ_ONLY,
    } | changes
    return ToolSpec(**fields)


def test_an_example_that_expects_its_arguments_refused_must_be_refused() -> None:
    works = Example(args={"formula": "Si"}, shows="a formula")
    tool(works, Example(args={"formula": 3}, shows="a number is refused", error="invalid_arguments"))
    with pytest.raises(RegistryError, match="is accepted, though it expects its arguments refused"):
        tool(Example(args={"formula": "Si"}, shows="wrongly expects a refusal", error="invalid_arguments"))
    with pytest.raises(RegistryError, match="is not valid"):
        tool(Example(args={"formula": 3}, shows="a refusal it does not expect"))


def test_an_example_s_error_kind_answers_and_form_are_checked() -> None:
    example = Example(args={"formula": "Si"}, shows="a choice", answers=("mp-149", {"pick": 2}), form=Form.CHAT)
    assert example.answers == ("mp-149", {"pick": 2}) and example.form is Form.CHAT
    with pytest.raises(ValidationError):
        Example(args={}, shows="x", error="Not A Kind")
    with pytest.raises(ValidationError):
        Example(args={}, shows="x", form="web")  # type: ignore[arg-type]


def test_an_example_s_form_must_offer_the_tool() -> None:
    chat_only = tool(Example(args={"formula": "Si"}, shows="in Ada", form=Form.ADA), forms=frozenset({Form.CHAT}))
    with pytest.raises(RegistryError, match="example 1 runs in ada, which does not offer the tool"):
        ToolModule("demo", "Demo", "goldilocks-workbench", frozenset(Form), (chat_only,))


def test_the_examples_change_the_content_hash() -> None:
    refused = Example(args={"formula": 3}, shows="refused", error="invalid_arguments")
    assert tool().content_hash != tool(Example(args={"formula": "Si"}, shows="a formula"), refused).content_hash


@pytest.mark.parametrize("side_effect", sorted(NEED_STAND_INS))
def test_a_module_whose_tools_have_effects_needs_stand_ins(side_effect: SideEffect) -> None:
    effectful = tool(side_effect=side_effect)
    forms = frozenset({Form.AGENT})
    with pytest.raises(RegistryError, match="needs stand-ins for its examples"):
        ToolModule("demo", "Demo", "goldilocks-agent", forms, (effectful,))
    assert (
        ToolModule("demo", "Demo", "goldilocks-agent", forms, (effectful,), offline=nullcontext).offline is nullcontext
    )


@pytest.mark.parametrize("side_effect", [SideEffect.READ_ONLY, SideEffect.WRITES_LOCAL])
def test_reading_and_writing_drafts_run_without_stand_ins(side_effect: SideEffect) -> None:
    ToolModule("demo", "Demo", "goldilocks-workbench", frozenset(Form), (tool(side_effect=side_effect),))


@pytest.mark.parametrize("kind", sorted(PATH_FAILURES))
def test_no_example_may_expect_the_path_s_own_failures(kind: str) -> None:
    with pytest.raises(ValidationError, match="means the tool is broken or cannot run"):
        Example(args={"formula": "Si"}, shows="a broken tool", error=kind)


def test_at_least_one_example_shows_the_tool_working() -> None:
    refused = Example(args={"formula": 3}, shows="a number is refused", error="invalid_arguments")
    with pytest.raises(RegistryError, match="no example ends in a result"):
        tool(refused)
    tool(Example(args={"formula": "Si"}, shows="a formula"), refused)
