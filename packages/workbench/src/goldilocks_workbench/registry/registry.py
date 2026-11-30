"""Tool modules and the registry that lists them (D6, D10).

A tool group is a module in this repository (D10): the shared package's modules, the agent's, and Ada's
``slurm`` module. Each package keeps a list of its own modules, and a form builds its registry from the lists it
can import; the shared package imports neither form (plan, package boundaries). A module names the forms that offer
it (D3, D12), so adding a module means adding it and its entry in its package's list: no dispatcher or form changes
(D10; plan, M1). Entries are declarations from which the catalogue and profiles are generated (plan, M1), as in
matsim-agents' capability registry (``src/matsim_agents/execution/capabilities.py:21-80`` @b5f7402, design only).

A module may name only forms that can import its package. A module in a package that chat or Ada imports holds no
tool those forms cannot run, whichever forms it names, since they import every module of that package (their
``modules.py``): the sandbox and the local MLIP modules live in goldilocks-agent (plan, package boundaries). A catalogue
or profile made for a form from a registry of every module so lists only what the form can offer.

A tool may be offered by fewer forms than its module, such as DFT's bundle download in chat only, and a module may set
limits for a form, such as Structure Builder's size limits in chat (ada D6): both are declared here, on the module, so
that adding a module changes no form (D6, D10).

A module also brings the stand-ins its tools run on offline (``offline``): fakes of its clients in process, recorded
responses, a fake scheduler's programs. ``tools/checks/examples_offline.py`` runs every example inside them, with the
network and starting programs blocked (D10); stand-ins that provide programs name them (``StandIns``), and only those
may start. A module with a tool that submits, deletes, runs a script or has no declared class must have stand-ins.
"""

from __future__ import annotations

import dataclasses
import difflib
import re
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, ClassVar, Final

from goldilocks_workbench.registry.side_effects import SideEffect
from goldilocks_workbench.registry.spec import Form, RegistryError, ToolSpec, frozen_json, is_json

FORMS_OF_PACKAGE: Final[Mapping[str, frozenset[Form]]] = MappingProxyType(
    {
        "goldilocks-workbench": frozenset(Form),
        "goldilocks-agent": frozenset({Form.AGENT}),
        "goldilocks-ada": frozenset({Form.ADA}),
    }
)
"""The packages that may define tool modules, only this repository's (D10), and the forms that can offer their
modules. Every form depends on the shared package; chat and Ada never import the agent nor each other, and the agent
does not depend on Ada (D1; ada D8; AGENTS.md, rule 4; ``tools/checks/import_boundary.py``)."""
PACKAGES: Final = frozenset(FORMS_OF_PACKAGE)
"""The packages that may define tool modules: only this repository's (D10)."""
LIGHT_FORMS: Final = frozenset({Form.CHAT, Form.ADA})
NOT_IN_LIGHT_FORMS: Final[Mapping[SideEffect, str]] = MappingProxyType(
    {
        SideEffect.SANDBOX: "the light forms offer no sandbox tool (D35, ada D10)",
        SideEffect.SUBMITS_LOCAL_MLIP_JOB: (
            "local MLIP jobs go through aiida-mlip, and the light forms import no AiiDA or MLIP package "
            "(owner's decision 7; AGENTS.md, rule 4)"
        ),
    }
)
"""Side-effect classes that a module in a package chat or Ada imports may not hold, with the reason."""
MODULE_NAME: Final = re.compile(r"[a-z][a-z0-9_]*")
LIMIT_NAME: Final = re.compile(r"[a-z][a-z0-9_]*")
NEED_STAND_INS: Final = frozenset(SideEffect) - {SideEffect.READ_ONLY, SideEffect.WRITES_LOCAL}
"""Side-effect classes whose tools the offline gate may run only on the module's stand-ins."""


@dataclass(frozen=True, slots=True)
class StandIns:
    """What a module's stand-ins may give the offline gate when they are entered: the programs they provide, by path,
    such as fake ``sbatch`` and ``ssh`` put first on ``PATH`` (ada plan, "The stand-ins"). Only these may start."""

    programs: tuple[str, ...] = ()


class Origin(StrEnum):
    """Where a registry entry comes from (hook 14)."""

    OFFICIAL = "official"
    CUSTOM = "custom"
    SHARED = "shared"


@dataclass(frozen=True, eq=False)
class ToolModule:
    """A group of tools (D6), such as Find in Databases. Modules compare and hash by identity."""

    name: str
    """The source part of its tools' IDs."""
    title: str
    package: str
    """The package of this repository that defines it."""
    forms: frozenset[Form]
    tools: tuple[ToolSpec, ...]
    limits: Mapping[Form, Mapping[str, Any]] = field(default_factory=dict)
    """Limits a form sets on this module's tools, by name, as JSON values, such as chat's ``max_atoms``; the dispatch
    path hands them to each call (``ToolContext.limits``)."""
    offline: Callable[[], AbstractContextManager[object]] | None = None
    """Puts the module's stand-ins in place for the offline examples gate, and takes them away again."""
    origin: ClassVar[Origin] = Origin.OFFICIAL
    """Every tool module is official: tool groups are modules in this repository (D10)."""

    def __post_init__(self) -> None:
        problems: list[str] = []
        if not MODULE_NAME.fullmatch(self.name):
            problems.append("the name is not lower-case letters, digits and underscores")
        if not self.title.strip():
            problems.append("the title is empty")
        allowed = FORMS_OF_PACKAGE.get(self.package)
        if allowed is None:
            problems.append(f"{self.package!r} is not a package of this repository ({', '.join(sorted(PACKAGES))})")
        elif not self.forms <= allowed:
            outside = " and ".join(sorted(self.forms - allowed))
            problems.append(f"{outside} cannot import {self.package}, so cannot offer it")
        if not self.forms:
            problems.append("no form offers it")
        importers = sorted((self.forms if allowed is None else allowed) & LIGHT_FORMS)
        light = " and ".join(importers) + (" imports" if len(importers) == 1 else " import")
        for tool in self.tools:
            if tool.forms is not None and not tool.forms <= self.forms:
                outside = " and ".join(sorted(tool.forms - self.forms))
                problems.append(f"{tool.id} names {outside}, which does not offer its module")
            reason = NOT_IN_LIGHT_FORMS.get(tool.side_effect)
            if importers and reason:
                problems.append(
                    f"{tool.id} is {tool.side_effect.value}, and {light} every module of {self.package}: {reason}"
                )
        limit_problems = _limit_problems(self.limits, self.forms)
        problems += limit_problems
        if not limit_problems:
            object.__setattr__(self, "limits", MappingProxyType({f: frozen_json(v) for f, v in self.limits.items()}))
        problems += [
            f"{tool.id} is {tool.side_effect.value}, so the module needs stand-ins for its examples (offline)"
            for tool in self.tools
            if self.offline is None and tool.side_effect in NEED_STAND_INS
        ]
        problems += [
            f"{tool.id}'s example {number} runs in {example.form}, which does not offer the tool"
            for tool in self.tools
            for number, example in enumerate(tool.examples, start=1)
            if example.form is not None and example.form not in self.forms_of(tool)
        ]
        if not self.tools:
            problems.append("it has no tools")
        problems += [f"{tool.id} is not named '{self.name}:...'" for tool in self.tools if tool.source != self.name]
        ids = [tool.id for tool in self.tools]
        problems += [f"{tool_id} is given twice" for tool_id in sorted({i for i in ids if ids.count(i) > 1})]
        if problems:
            raise RegistryError([f"module {self.name}: {problem}" for problem in problems])

    def forms_of(self, tool: ToolSpec) -> frozenset[Form]:
        """The forms that offer the tool: its own, or else its module's."""
        return self.forms if tool.forms is None else tool.forms & self.forms

    def for_form(self, form: Form) -> ToolModule | None:
        """The module as the form offers it: only the tools the form offers, or None if it offers none."""
        if form not in self.forms:
            return None
        tools = tuple(tool for tool in self.tools if form in self.forms_of(tool))
        if not tools:
            return None
        return self if tools == self.tools else dataclasses.replace(self, tools=tools)


def _limit_problems(limits: object, forms: frozenset[Form]) -> list[str]:
    if not isinstance(limits, Mapping):
        return ["its limits are not a mapping from form to limits"]
    problems: list[str] = []
    for form, values in limits.items():
        if form not in forms:
            problems.append(f"it sets limits for {form}, which does not offer it")
        if not isinstance(values, Mapping):
            problems.append(f"the limits for {form} are not a mapping from name to value")
            continue
        problems += [
            f"the limit {name!r} is not lower-case letters, digits and underscores"
            for name in values
            if not (isinstance(name, str) and LIMIT_NAME.fullmatch(name))
        ]
        if not is_json(dict(values)):
            problems.append(f"the limits for {form} are not JSON values")
    return problems


class Registry:
    """The tool modules a form can use, and their tools."""

    def __init__(self, modules: Iterable[ToolModule]) -> None:
        self._modules: dict[str, ToolModule] = {}
        self._tools: dict[str, ToolSpec] = {}
        self._module_of: dict[str, ToolModule] = {}
        model_names: dict[str, str] = {}
        problems: list[str] = []
        for module in modules:
            if module.name in self._modules:
                problems.append(f"two modules are named {module.name!r}")
                continue
            self._modules[module.name] = module
            for tool in module.tools:
                if tool.model_name in model_names:
                    problems.append(
                        f"{model_names[tool.model_name]} and {tool.id} share the model name {tool.model_name!r}"
                    )
                    continue
                model_names[tool.model_name] = tool.id
                self._tools[tool.id] = tool
                self._module_of[tool.id] = module
        if problems:
            raise RegistryError(problems)

    @property
    def modules(self) -> tuple[ToolModule, ...]:
        return tuple(self._modules.values())

    @property
    def tools(self) -> tuple[ToolSpec, ...]:
        return tuple(self._tools.values())

    def get(self, tool_id: str) -> ToolSpec:
        """The tool with this ID; an unknown ID is refused with the closest one, never aliased (D10)."""
        try:
            return self._tools[tool_id]
        except KeyError:
            close = difflib.get_close_matches(tool_id, self._tools, n=1)
            hint = f"; did you mean {close[0]}?" if close else ""
            raise RegistryError([f"no tool has the ID {tool_id!r}{hint}"]) from None

    def module_of(self, tool_id: str) -> ToolModule:
        """The module that holds the tool: its package, origin and forms."""
        self.get(tool_id)
        return self._module_of[tool_id]

    def for_form(self, form: Form) -> Registry:
        """The registry of the modules and tools this form offers (D3, D12)."""
        offered = (module.for_form(form) for module in self._modules.values())
        return Registry(module for module in offered if module is not None)
