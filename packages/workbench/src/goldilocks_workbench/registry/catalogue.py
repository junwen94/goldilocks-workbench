"""The catalogue and the interfaces a model is shown, generated from the registry (D27; plan, M1).

D27 plans in two steps. Step 1 shows a short catalogue, one line per recipe and per tool, from which the model picks
a recipe or none and the tools it needs; step 2 shows the full interfaces of the chosen tools only. A line is
``name: summary``, as spike S1b measured it (``spikes/S1/s1_catalogue.py``: recipes first, then tools; 873 tokens on
51 lines, 1,221 on 81, with recall kept; ``changes/2026-11-25-workbench/spikes/S1b-qwen-routing.md``). A tool's name
is the one the model calls it by (``ToolSpec.model_name``), so that it reads the same in step 1, in step 2 and in a
call. Recipes come with M6, so here they are given by the caller.

budgets.toml holds the catalogue to 1,200 tokens and a line to 40, counted with qwen3.8 27B's tokenizer by
``tools/checks/budgets.py`` on every form's catalogue (D11). A tool that cannot run here is left out at run time
(``available_only``) and shown disabled in the GUI with its reason (plan, hook 14); the check measures the full
catalogue, its upper bound.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from goldilocks_workbench.registry.registry import Registry
from goldilocks_workbench.registry.spec import ToolSpec

RECIPE_NAME: Final = re.compile(r"recipe_[a-z0-9_]+")
"""A recipe's name in the catalogue: marked as a recipe, as S1b's ``recipe.`` names were, in the characters a tool's
model name uses."""


@dataclass(frozen=True, slots=True)
class Recipe:
    """A catalogue line for a recipe: a plan with open slots (D9, D27)."""

    name: str
    summary: str

    def __post_init__(self) -> None:
        if not RECIPE_NAME.fullmatch(self.name):
            raise ValueError(
                f"a recipe's name is 'recipe_' and lower-case letters, digits and underscores: {self.name!r}"
            )
        if not self.summary.strip() or self.summary.splitlines() != [self.summary]:
            raise ValueError("a recipe's summary is one non-empty line")


def catalogue_line(tool: ToolSpec) -> str:
    """The tool's line in the catalogue: the name the model calls it by and its one-line summary."""
    return f"{tool.model_name}: {tool.summary}"


def catalogue(registry: Registry, recipes: Sequence[Recipe] = (), *, available_only: bool = False) -> str:
    """Step 1's catalogue: one line per recipe, then one per tool, in the registry's order."""
    tools = [tool for tool in registry.tools if not available_only or _available(tool)]
    clashes = sorted({recipe.name for recipe in recipes} & {tool.model_name for tool in registry.tools})
    if clashes:
        raise ValueError(f"a recipe and a tool share a name: {', '.join(clashes)}")
    lines = [f"{recipe.name}: {recipe.summary}" for recipe in recipes] + [catalogue_line(tool) for tool in tools]
    return "\n".join(lines)


def interface(tool: ToolSpec) -> dict[str, Any]:
    """Step 2's view of one tool: the name the model calls it by, its registry ID, summary, input schema and return
    schema (D27)."""
    return {
        "name": tool.model_name,
        "id": tool.id,
        "summary": tool.summary,
        "input": tool.input_schema,
        "returns": tool.return_schema,
    }


def interfaces_text(tools: Iterable[ToolSpec]) -> str:
    """Step 2's text for the chosen tools: their interfaces as compact JSON, one per line."""
    return "\n".join(
        json.dumps(interface(tool), ensure_ascii=False, separators=(",", ":"), sort_keys=True) for tool in tools
    )


def _available(tool: ToolSpec) -> bool:
    try:
        return tool.availability().available
    except Exception:
        return False
