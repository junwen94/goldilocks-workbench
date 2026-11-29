"""A form's profile, generated from the registry (plan, M1; D3, D6; ada D3, ada D6).

A profile is what a form offers: its tools, with the limits it sets on their modules; its catalogue (D27); which
tools ask the user before they run (D10, D25, ada D5.6); and, for a light form, the tool calls a turn allows (D11;
budgets.toml). It is generated, never written by hand: each module names the forms that offer it and the limits each
sets (``ToolModule``), so adding a module changes no form (D6, D10). The form's own prompt and model come with its
milestone (M2; M18 for chat; the ada plan's A1 and A2 for Ada).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from goldilocks_workbench.budgets import load_budgets
from goldilocks_workbench.registry.catalogue import Recipe, catalogue
from goldilocks_workbench.registry.registry import LIGHT_FORMS, Registry
from goldilocks_workbench.registry.side_effects import needs_confirmation
from goldilocks_workbench.registry.spec import Form, ToolSpec


@dataclass(frozen=True, eq=False)
class Profile:
    """What one form offers, from a registry that may hold every module."""

    form: Form
    source: Registry
    """The registry the profile is generated from; ``registry`` is the part of it the form offers."""
    recipes: Sequence[Recipe] = field(default=())

    @cached_property
    def registry(self) -> Registry:
        return self.source.for_form(self.form)

    @property
    def tools(self) -> tuple[ToolSpec, ...]:
        return self.registry.tools

    @cached_property
    def catalogue(self) -> str:
        """The form's full catalogue, every tool included; at run time ``catalogue(..., available_only=True)``."""
        return catalogue(self.registry, self.recipes)

    def limits(self, tool: ToolSpec) -> Mapping[str, Any]:
        """The limits this form sets on the tool's module, such as chat's size limits on Structure Builder."""
        return self.registry.module_of(tool.id).limits.get(self.form, {})

    @cached_property
    def asks_first(self) -> frozenset[str]:
        """The tools whose side-effect class asks the user before each call that no approved plan covers (D10, D25;
        ada D5.6), by the names the model calls them, which is how a tool node and LangChain's human-in-the-loop
        middleware name them."""
        return frozenset(tool.model_name for tool in self.tools if needs_confirmation(tool.side_effect))

    @property
    def tool_calls_per_turn(self) -> int | None:
        """The tool calls a turn allows in a light form (D11, budgets.toml's ``light_agent``); None for the agent."""
        return load_budgets().light_agent.tool_calls_per_turn if self.form in LIGHT_FORMS else None
