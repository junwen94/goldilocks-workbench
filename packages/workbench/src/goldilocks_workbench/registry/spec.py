"""A tool's registry entry, as data (plan, M1; D10; hook 14).

A tool is Python: a function with a Pydantic input model and a return model (D10). The catalogue shows the model a
tool's name and summary (D27, step 1), and a chosen tool's interface shows its input and return schemas (D27, step
2). The version, side-effect class, output cap (``validation.caps``), tags, availability and examples stay with the
framework (ToolUniverse's descriptor split, ``src/tooluniverse/base_tool.py:85-90`` @7bd560b, design only).
Availability says why a tool cannot run here, as ChemGraph's runtime requirements do
(``src/chemgraph/registry/tools.py:47-112`` @dcb129e, design only).

An entry is checked when it is made, and every problem is reported at once:
- the ID is ``source:name`` (hook 14), the source being the name of the tool's module;
- the input model, and every object inside it, refuses unknown keys (``extra="forbid"``; plan, M1), and every
  choice between objects in it is labelled, a discriminated union (plan, owner's decision 18);
- there is at least one example, and each example's arguments pass the same check as a live call
  (``validation.arguments``; D10; plan, M1); every hint in the input can be used by a refusal;
- every number and every ``Value`` in the input and return schemas has a declared unit (D10), and in the result a
  number whose unit is not ``1`` is a ``Value``, which carries an evidence kind (hook 7; plan, owner's decision 15),
  unless its unit marks it as operational, such as a job's wall time (owner's decision 16). The result is checked
  both as written, the schema the model reads, and as read back, so that a field that is text when written and a
  number when read, such as a ``Decimal``, cannot avoid either rule;
- the result is a JSON object with declared fields, and keeps none its schema does not declare (``extra='allow'``),
  so that no number escapes the unit rule and the output cap (``validation.caps``) cuts what the schema describes;
- the output cap lies between ``MINIMUM_CAP`` and budgets.toml's (D10).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from types import MappingProxyType
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from goldilocks_workbench.budgets import load_budgets
from goldilocks_workbench.contracts.errors import INVALID_ARGUMENTS
from goldilocks_workbench.contracts.values import CARRIES_UNIT_KEY, DIMENSIONLESS, OPERATIONAL_KEY, UNIT_KEY
from goldilocks_workbench.registry.side_effects import POLICIES, CatchUp, SideEffect
from goldilocks_workbench.validation.arguments import ArgumentsRefused, check_arguments, hint_problems
from goldilocks_workbench.validation.caps import MINIMUM_CAP

TOOL_ID: Final = re.compile(r"[a-z][a-z0-9_]*:[a-z][a-z0-9_]*")
VERSION: Final = re.compile(r"\d+\.\d+\.\d+")
TAG: Final = re.compile(r"[a-z][a-z0-9-]*")
MODEL_NAME_LIMIT: Final = 64
"""The longest function name that model APIs accept."""


class RegistryError(ValueError):
    """A registry entry, module or lookup is not valid. Lists every problem found."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems: tuple[str, ...] = tuple(problems)


class Form(StrEnum):
    """The forms of the Workbench (D1)."""

    CHAT = "chat"
    AGENT = "agent"
    ADA = "ada"


@dataclass(frozen=True, slots=True)
class Availability:
    """Whether a tool can run here; if not, why, and what would make it available."""

    available: bool
    reason: str = ""

    def __post_init__(self) -> None:
        if not self.available and not self.reason.strip():
            raise ValueError("an unavailable tool says why")


AVAILABLE: Final = Availability(available=True)


def always_available() -> Availability:
    return AVAILABLE


PATH_FAILURES: Final = frozenset(
    {"tool_error", "invalid_result", "no_result", "result_too_large", "unavailable", "unknown_tool", "error_too_large"}
)
"""The error kinds the dispatch path gives when a tool is broken or cannot run; no example may expect them."""


class Example(BaseModel):
    """A call the tool must handle. ``tools/checks/examples_offline.py`` runs every example offline, through the
    dispatch path in a tool node, with the module's stand-ins and no network (D10)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    args: dict[str, JsonValue]
    shows: str = Field(min_length=1, description="What the example shows.")
    error: str | None = Field(
        default=None,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="The kind of error envelope the call must end in, such as a form's limit refusing; None: a result.",
    )
    answers: tuple[JsonValue, ...] = Field(
        default=(), description="The user's answers to the tool's pauses (interrupt()), in order."
    )
    form: Form | None = Field(default=None, description="The form whose limits the call runs under; None: none.")

    @field_validator("error")
    @classmethod
    def _not_a_failure_of_the_path(cls, error: str | None) -> str | None:
        if error in PATH_FAILURES:
            raise ValueError(f"{error} means the tool is broken or cannot run; an example shows what it handles")
        return error


def is_json(value: object) -> bool:
    """Whether the value is plain JSON: text-keyed objects, lists, text, finite numbers, booleans and null."""
    if value is None or isinstance(value, str | bool | int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list | tuple):
        return all(is_json(item) for item in value)
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and is_json(item) for key, item in value.items())
    return False


def frozen_json(value: Any) -> Any:
    """A JSON value that cannot be changed: objects as read-only mappings, lists as tuples, all the way down."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: frozen_json(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(frozen_json(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class ToolContext:
    """What the dispatch path tells a tool about the call: its ID, and the form it runs in with the limits that form
    sets on the tool's module, such as Structure Builder's size limits in chat (ada D6; ``ToolModule.limits``). A tool
    holds to its limits itself and refuses with a typed error naming the limit (plan, M3)."""

    tool_call_id: str
    form: Form | None = None
    limits: Mapping[str, JsonValue] = field(default_factory=lambda: MappingProxyType({}))


ToolRun = Callable[[Any, ToolContext], object]
"""Called with the validated input model and the context. Returns an instance of the return model or an
``ErrorEnvelope``, or an awaitable of one."""


@dataclass(frozen=True, eq=False)
class ToolSpec:
    """One tool's registry entry. Entries compare and hash by identity."""

    id: str
    version: str
    summary: str
    input_model: type[BaseModel]
    return_model: type[BaseModel]
    run: ToolRun
    examples: tuple[Example, ...]
    side_effect: SideEffect = SideEffect.UNDECLARED
    output_cap_tokens: int | None = None
    """Between ``MINIMUM_CAP`` and the cap in budgets.toml (D10); None takes that cap."""
    tags: tuple[str, ...] = ()
    availability: Callable[[], Availability] = always_available
    forms: frozenset[Form] | None = None
    """The forms that offer this tool, when fewer than its module's, such as DFT's bundle download in chat only (plan,
    module table); None offers it wherever its module is offered."""

    def __post_init__(self) -> None:
        problems = _problems(self)
        if problems:
            raise RegistryError([f"{self.id}: {problem}" for problem in problems])

    @property
    def source(self) -> str:
        return self.id.partition(":")[0]

    @property
    def name(self) -> str:
        return self.id.partition(":")[2]

    @property
    def output_cap(self) -> int:
        """The most tokens of JSON a call returns to the model (D10), counted by the estimate (owner's decision 22)."""
        return self.output_cap_tokens or load_budgets().tool_results.output_cap

    @property
    def runs_again_safely(self) -> bool:
        """Whether calling the tool again repeats no effect: its catch-up is ``run_again``, a read-only tool's."""
        return POLICIES[self.side_effect].catch_up is CatchUp.RUN_AGAIN

    @property
    def model_name(self) -> str:
        """The name the model calls the tool by: model APIs allow no colon in a function name."""
        return self.id.replace(":", "_")

    @cached_property
    def input_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()

    @cached_property
    def return_schema(self) -> dict[str, Any]:
        return self.return_model.model_json_schema(mode="serialization")

    @cached_property
    def content_hash(self) -> str:
        """A digest of the entry's content (hook 14). Recorded; it never decides whether a paused run resumes
        (D24)."""
        content = {
            "id": self.id,
            "version": self.version,
            "summary": self.summary,
            "side_effect": self.side_effect.value,
            "output_cap_tokens": self.output_cap_tokens,
            "tags": list(self.tags),
            "forms": None if self.forms is None else sorted(self.forms),
            "input": self.input_schema,
            "return": self.return_schema,
            "examples": [example.model_dump(mode="json") for example in self.examples],
        }
        canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


def schema_problems(schema: Mapping[str, Any], *, role: str, arguments: bool) -> list[str]:
    """What a tool's JSON schema lacks: a unit on every number and every record that carries one, such as ``Value``
    (D10); in a result, a ``Value`` for every number whose unit is not ``1`` and not operational (hook 7; owner's
    decisions 15 and 16); for
    arguments, the refusal of unknown keys on every object (plan, M1) and a label on every choice between objects
    (owner's decision 18). A unit on a field covers its items, entries and branches; a record that carries its own
    unit is not looked into."""
    definitions: Mapping[str, Any] = schema.get("$defs", {})
    problems: list[str] = []
    visited: set[tuple[str, str | None, bool]] = set()

    def walk(node: object, path: str, unit: str | None, operational: bool = False) -> None:
        if not isinstance(node, Mapping):
            return
        where = f"{role} field {path}" if path else f"the {role}"
        declared = node.get(UNIT_KEY)
        if isinstance(declared, str):
            unit, operational = declared, node.get(OPERATIONAL_KEY) is True
        reference = node.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/$defs/"):
            seen = (reference.removeprefix("#/$defs/"), unit, operational)
            if seen not in visited:
                visited.add(seen)
                walk(definitions.get(seen[0]), path, unit, operational)
            return
        if node.get(CARRIES_UNIT_KEY):
            if unit is None:
                problems.append(f"{where} is a {node.get('title', 'record')} with no unit")
            return
        if _is_number(node):
            if unit is None:
                problems.append(f"{where} is a number with no unit")
            elif not arguments and unit != DIMENSIONLESS and not operational:
                problems.append(f"{where} is a number in {unit}; a result with a unit other than 1 is a Value")
        if arguments and "properties" in node and node.get("additionalProperties") is not False:
            problems.append(f"{where} does not refuse unknown keys (extra='forbid')")
        if not arguments and "properties" in node and node.get("additionalProperties") is True:
            problems.append(f"{where} keeps fields its schema does not declare (extra='allow')")
        if arguments and "discriminator" not in node and _unlabelled_choice(node, definitions):
            problems.append(f"{where} is a choice between objects with no label; make it a discriminated union")
        for name, child in node.get("properties", {}).items():
            walk(child, f"{path}.{name}" if path else name, None)
        for child in node.get("patternProperties", {}).values():
            walk(child, f"{path}[]", unit, operational)
        for key in ("items", "additionalProperties"):
            walk(node.get(key), f"{path}[]", unit, operational)
        for index, child in enumerate(node.get("prefixItems", ())):
            walk(child, f"{path}[{index}]", unit, operational)
        for key in ("anyOf", "oneOf", "allOf"):
            for child in node.get(key, ()):
                walk(child, path, unit, operational)

    walk(schema, "", None)
    return problems


def _unlabelled_choice(node: Mapping[str, Any], definitions: Mapping[str, Any]) -> bool:
    """Whether the node offers two or more values, one of them an object, with no discriminator."""
    branches = [_target(b, definitions) for b in node.get("anyOf") or node.get("oneOf") or ()]
    real = [b for b in branches if b.get("type") != "null"]
    return len(real) > 1 and any(b.get("type") == "object" or "properties" in b for b in real)


def _target(node: object, definitions: Mapping[str, Any]) -> Mapping[str, Any]:
    while isinstance(node, Mapping) and isinstance(node.get("$ref"), str):
        node = definitions.get(node["$ref"].removeprefix("#/$defs/"), {})
    return node if isinstance(node, Mapping) else {}


def _is_object(schema: Mapping[str, Any]) -> bool:
    """Whether the schema, after its reference, is an object with declared fields."""
    return isinstance(_target(schema, schema.get("$defs", {})).get("properties"), Mapping)


def _is_number(node: Mapping[str, Any]) -> bool:
    types = node.get("type")
    if types in ("number", "integer") or (isinstance(types, list) and {"number", "integer"} & set(types)):
        return True
    values = [*node.get("enum", ()), *([node["const"]] if "const" in node else [])]
    return any(isinstance(value, int | float) and not isinstance(value, bool) for value in values)


def _problems(spec: ToolSpec) -> list[str]:
    problems: list[str] = []
    if not TOOL_ID.fullmatch(spec.id):
        problems.append("the ID is not 'source:name' in lower-case letters, digits and underscores")
    elif len(spec.model_name) > MODEL_NAME_LIMIT:
        problems.append(f"the model name {spec.model_name!r} is longer than {MODEL_NAME_LIMIT} characters")
    if not VERSION.fullmatch(spec.version):
        problems.append(f"the version {spec.version!r} is not MAJOR.MINOR.PATCH")
    if not spec.summary.strip() or spec.summary.splitlines() != [spec.summary]:
        problems.append("the summary is not one non-empty line")
    ceiling = load_budgets().tool_results.output_cap
    if spec.output_cap_tokens is not None and not MINIMUM_CAP <= spec.output_cap_tokens <= ceiling:
        problems.append(f"the output cap is not between {MINIMUM_CAP} tokens and budgets.toml's {ceiling}")
    problems += [
        f"the tag {tag!r} is not lower-case letters, digits and hyphens" for tag in spec.tags if not TAG.fullmatch(tag)
    ]
    if len(set(spec.tags)) != len(spec.tags):
        problems.append("a tag is given twice")
    if spec.forms is not None and not spec.forms:
        problems.append("it names no form; leave forms out to offer it wherever its module is")
    schemas: dict[str, Mapping[str, Any]] = {}
    for role, model, attribute in (
        ("input", spec.input_model, "input_schema"),
        ("result", spec.return_model, "return_schema"),
    ):
        if not (isinstance(model, type) and issubclass(model, BaseModel)):
            problems.append(f"the {role} model is not a Pydantic model")
            continue
        try:
            schemas[role] = getattr(spec, attribute)
            # The result as read back too: a Decimal is text when written and a number when read.
            checked = [schemas[role], model.model_json_schema()] if role == "result" else [schemas[role]]
        except Exception as error:
            problems.append(f"the {role} schema cannot be made: {type(error).__name__}: {error}")
            continue
        found = [p for schema in checked for p in schema_problems(schema, role=role, arguments=role == "input")]
        problems += list(dict.fromkeys(found))
        if role == "result" and not _is_object(schemas[role]):
            problems.append("the result is not a JSON object with fields (a RootModel, say)")
    if "input" in schemas:
        problems += [f"input field {problem}" for problem in hint_problems(spec.input_model)]
    if not spec.examples:
        problems.append("the tool has no examples")
    elif all(example.error is not None for example in spec.examples):
        problems.append("no example ends in a result; at least one must show the tool working")
    if "input" in schemas:
        for number, example in enumerate(spec.examples, start=1):
            problem = _example_problem(spec.input_model, example)
            if problem:
                problems.append(f"example {number} ({example.shows}) {problem}")
    return problems


def _example_problem(model: type[BaseModel], example: Example) -> str | None:
    """Arguments that pass the live check, or are refused by it when the example expects that refusal."""
    try:
        check_arguments(model, example.args)
    except ArgumentsRefused as refused:
        return None if example.error == INVALID_ARGUMENTS else f"is not valid: {refused}"
    except Exception as error:
        return f"raised {type(error).__name__}: {error}"
    return "is accepted, though it expects its arguments refused" if example.error == INVALID_ARGUMENTS else None
