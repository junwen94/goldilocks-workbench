"""Each form's registry and profile come from its packages' module lists, so adding a module changes no dispatcher
or form (plan, M1; D6, D10)."""

from __future__ import annotations

from typing import Annotated

import pytest
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
from goldilocks_workbench.dispatch import Dispatcher, MemoryStore, Outcome
from goldilocks_workbench.dispatch.langchain import langchain_tools
from goldilocks_workbench.registry import Example, Form, SideEffect, ToolContext, ToolModule, ToolSpec


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formula: str


class Found(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]


def look(args: Query, context: ToolContext) -> Found:
    return Found(count=len(args.formula))


@pytest.fixture(autouse=True)
def empty_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every package's list as it is before any module, whatever the repository holds now."""
    import goldilocks_ada.modules
    import goldilocks_agent.modules
    import goldilocks_chat.modules

    for form_modules in (goldilocks_chat.modules, goldilocks_agent.modules, goldilocks_ada.modules):
        monkeypatch.setattr(form_modules, "SHARED", ())
    monkeypatch.setattr(goldilocks_agent.modules, "MODULES", ())
    monkeypatch.setattr(goldilocks_ada.modules, "MODULES", ())


def module(name: str, package: str = "goldilocks-workbench", forms: frozenset[Form] = frozenset(Form)) -> ToolModule:
    spec = ToolSpec(
        id=f"{name}:look",
        version="1.0.0",
        summary="Look a formula up.",
        input_model=Query,
        return_model=Found,
        run=look,
        examples=(Example(args={"formula": "Si"}, shows="a formula"),),
        side_effect=SideEffect.READ_ONLY,
    )
    return ToolModule(name, name.title(), package, forms, (spec,))


# Adding a module changes no dispatcher (plan, M1)


def test_adding_a_module_to_its_package_s_list_changes_no_dispatcher_or_form(monkeypatch: pytest.MonkeyPatch) -> None:
    import goldilocks_ada.modules
    import goldilocks_agent.modules
    import goldilocks_chat.modules

    new = module("finder")
    for form_modules in (goldilocks_chat.modules, goldilocks_agent.modules, goldilocks_ada.modules):
        assert form_modules.profile().tools == ()
        monkeypatch.setattr(form_modules, "SHARED", (new,))
        profile = form_modules.profile()
        assert [t.id for t in profile.tools] == ["finder:look"]
        assert profile.catalogue == "finder_look: Look a formula up."
        dispatcher = Dispatcher(profile.registry, MemoryStore())
        outcome = dispatcher.call("finder_look", {"formula": "GaAs"}, ToolContext("c1", form=profile.form))
        assert isinstance(outcome, Outcome) and outcome.error is None
        assert [t.name for t in langchain_tools(profile.registry, MemoryStore(), form=profile.form)] == ["finder_look"]


def test_a_form_s_own_module_reaches_only_that_form(monkeypatch: pytest.MonkeyPatch) -> None:
    import goldilocks_ada.modules
    import goldilocks_agent.modules
    import goldilocks_chat.modules

    monkeypatch.setattr(goldilocks_ada.modules, "MODULES", (module("slurm", "goldilocks-ada", frozenset({Form.ADA})),))
    assert [t.id for t in goldilocks_ada.modules.profile().tools] == ["slurm:look"]
    assert goldilocks_agent.modules.profile().tools == () and goldilocks_chat.modules.profile().tools == ()
