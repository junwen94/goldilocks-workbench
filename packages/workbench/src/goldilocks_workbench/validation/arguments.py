"""A call's arguments are checked before the tool runs, and every problem is reported at once (plan, M1; D10).

Only JSON types are converted, and only where a field has a single type: a string that holds a finite JSON number
becomes that number, an integral number becomes an integer, the strings true and false, in any case, become
booleans. Nothing is converted under a union of two or more possible values (``anyOf``; plan, M1), or between
units (D10): "60 Ry" for a number in Ry, or "6x6x6" for an array, is refused, not parsed. An optional field, whose
only other value is null, is converted as its one type (plan, owner's decision 17), and a labelled union (owner's
decision 18) in the branch its label names (owner's decision 20); with no label, or one that names no branch,
nothing is converted. A number that is not finite is refused by name wherever it stands. Pydantic then validates in
strict JSON mode, so nothing else is coerced. An unknown name is refused with the closest known one (``extra=
"forbid"`` with "did you mean"; plan, M1), named as the schema the model sees names it (a field's alias, where it
has one), and a wrong name is never mapped to the right one (plan, "Conflicts, resolved": "no aliasing of names,
paths or IDs").

A refusal lists every problem, unknown names first, in the words of spike S1a's ten broken calls, with which one
rewrite fixed 60 of 60 (``changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md``; ``spikes/S1/s1_mechanics.py``,
r01 to r10). Design references, re-implemented: ToolUniverse's validation layer for small models, whose name
matching widens from case to separators to a fuzzy match (``src/tooluniverse/base_tool.py:274-339, 359-624``
@7bd560b), without its conversion under ``anyOf``, which turned "366" into 366 where a string was allowed
(``src/tooluniverse/execute_function.py:4553-4566`` @7bd560b); MatBrain's validation before dispatch
(``agent/matbrain/validators.py:44-90`` @ed404b6, design only), without its dropping of a null passed for an
optional argument: a null where a field has a default is refused like any other wrong type, not corrected.
"""

from __future__ import annotations

import difflib
import functools
import json
import math
import re
import types
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Annotated, Any, Final, Literal, Union, get_args, get_origin

from pydantic import BaseModel, Discriminator, ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import ErrorDetails

from goldilocks_workbench.contracts.errors import INVALID_ARGUMENTS, ErrorEnvelope, Problem
from goldilocks_workbench.contracts.hints import NameHints, ValueHints
from goldilocks_workbench.contracts.values import DIMENSIONLESS, UNIT_KEY

JSON_NUMBER: Final = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
NAME_CUTOFF: Final = 0.8
"""How close an unknown name must be to a known one to be suggested (ToolUniverse's cutoff)."""

Loc = tuple[int | str, ...]


class ArgumentsRefused(Exception):
    """The arguments do not fit the tool's input model; ``problems`` lists every reason."""

    def __init__(self, problems: Sequence[Problem]) -> None:
        super().__init__("; ".join(f"{p.field}: {p.problem}" if p.field else p.problem for p in problems))
        self.problems: tuple[Problem, ...] = tuple(problems)

    def __reduce__(self) -> tuple[type[ArgumentsRefused], tuple[tuple[Problem, ...]]]:
        return (type(self), (self.problems,))


def check_arguments(model: type[BaseModel], arguments: object) -> BaseModel:
    """The validated input for a call, or ``ArgumentsRefused`` with every problem."""
    if not isinstance(arguments, Mapping):
        raise ArgumentsRefused([Problem(field="", problem=f"expected an object of arguments, got {_kind(arguments)}")])
    schema = _schema(model)
    definitions: Mapping[str, Any] = schema.get("$defs", {})
    early: dict[Loc, str] = {}
    try:
        converted = _finite(_convert(dict(arguments), schema, definitions, (), early), (), early)
        text = json.dumps(converted, allow_nan=False)
    except RecursionError:
        raise ArgumentsRefused([Problem(field="", problem="the arguments are nested too deeply")]) from None
    except (TypeError, ValueError):
        raise ArgumentsRefused([Problem(field="", problem="the arguments are not JSON values")]) from None
    try:
        model_input = model.model_validate_json(text, strict=True)
        errors: list[ErrorDetails] = []
    except ValidationError as error:
        errors = error.errors()
    if not errors and not early:
        return model_input
    found = {_path(loc): problem for loc, problem in early.items()}
    for detail in errors:
        path, problem, at_union = _problem(detail, model, schema, converted)
        if at_union and any(p.startswith((f"{path}.", f"{path}[")) for p in map(_path, early)):
            continue  # the union fails on the null that stands for a number named below it
        if not any(path == p or path.startswith((f"{p}.", f"{p}[")) for p in found):
            found[path] = problem
    problems = [Problem(field=path, problem=problem) for path, problem in found.items()]
    raise ArgumentsRefused(sorted(problems, key=lambda p: not p.problem.startswith("unknown argument")))


def refusal(model_name: str, problems: Sequence[Problem]) -> ErrorEnvelope:
    """The envelope for refused arguments, in the shape S1a measured."""
    return ErrorEnvelope(
        kind=INVALID_ARGUMENTS,
        retriable=True,
        problems=tuple(problems),
        next_steps=f"Call {model_name} again with corrected arguments.",
    )


@functools.cache
def _schema(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()


# Conversion between JSON types; a number that is not finite is a problem of its own, and stands as null meanwhile


def _convert(
    value: Any, node: Mapping[str, Any], definitions: Mapping[str, Any], loc: Loc, early: dict[Loc, str]
) -> Any:
    node = _resolve(node, definitions)
    if isinstance(value, float) and not math.isfinite(value):
        early[loc] = "expected a finite number, got one that is not"
        return None
    branches = node.get("anyOf") or node.get("oneOf")
    if branches:
        real = [b for b in branches if _resolve(b, definitions).get("type") != "null"]
        branch = real[0] if len(real) == 1 else _labelled(node, value)
        if branch is None or value is None:
            return value
        return _convert(value, branch, definitions, loc, early)
    kind = node.get("type")
    if kind in ("number", "integer") and isinstance(value, str) and JSON_NUMBER.fullmatch(value):
        try:
            value = json.loads(value)
        except ValueError:
            return value
        if isinstance(value, float) and not math.isfinite(value):
            early[loc] = f"expected a finite number{_unit(node)}, got one that is not"
            return None
    if kind == "number" and isinstance(value, int) and not isinstance(value, bool):
        try:
            float(value)
        except OverflowError:
            early[loc] = f"expected a finite number{_unit(node)}, got one too large"
            return None
    if kind == "integer" and isinstance(value, float) and value.is_integer():
        return int(value)
    if kind == "boolean" and isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    if kind == "array" and isinstance(value, list):
        prefix, items = node.get("prefixItems", []), node.get("items")
        return [
            _convert(v, prefix[i] if i < len(prefix) else items or {}, definitions, (*loc, i), early)
            for i, v in enumerate(value)
        ]
    if kind == "object" and isinstance(value, dict):
        return {key: _convert(v, _entry(key, node), definitions, (*loc, key), early) for key, v in value.items()}
    return value


def _labelled(node: Mapping[str, Any], value: object) -> Mapping[str, Any] | None:
    """The branch of a labelled union (owner's decision 18) that the value's label names, or None."""
    discriminator = node.get("discriminator")
    if not isinstance(discriminator, Mapping) or not isinstance(value, Mapping):
        return None
    label = value.get(discriminator.get("propertyName"))
    target = discriminator.get("mapping", {}).get(label) if isinstance(label, str) else None
    return {"$ref": target} if isinstance(target, str) else None


def _finite(value: Any, loc: Loc, early: dict[Loc, str]) -> Any:
    """Every number that is not finite as a problem of its own, and null meanwhile, wherever it stands: ``_convert``
    does not reach those under a union of two or more values, or in a field that takes any JSON value."""
    if isinstance(value, float) and not math.isfinite(value):
        early[loc] = "expected a finite number, got one that is not"
        return None
    if isinstance(value, list | tuple):
        return [_finite(v, (*loc, i), early) for i, v in enumerate(value)]
    if isinstance(value, dict):
        return {key: _finite(v, (*loc, key), early) for key, v in value.items()}
    return value


def _entry(key: str, node: Mapping[str, Any]) -> Mapping[str, Any]:
    properties: Mapping[str, Any] = node.get("properties", {})
    if key in properties:
        return properties[key]  # type: ignore[no-any-return]
    patterns: Mapping[str, Any] = node.get("patternProperties", {})
    if len(patterns) == 1:
        # Pydantic's dict with a constrained key: one schema for every value, the key checked apart. The pattern is
        # never run here, since Python's backtracking regex could hang on a key the model wrote, and pydantic's own
        # check reads patterns Python cannot.
        return next(iter(patterns.values()))
    extra = node.get("additionalProperties")
    return extra if isinstance(extra, Mapping) else {}


def _resolve(node: Mapping[str, Any] | None, definitions: Mapping[str, Any]) -> Mapping[str, Any]:
    while isinstance(node, Mapping) and isinstance(node.get("$ref"), str):
        node = definitions.get(node["$ref"].removeprefix("#/$defs/"), {})
    return node if isinstance(node, Mapping) else {}


# Problems, in S1a's words


def _problem(
    error: ErrorDetails, model: type[BaseModel], schema: Mapping[str, Any], converted: object
) -> tuple[str, str, bool]:
    """The path and the words of one pydantic error, and whether it stands at a union that names no branch."""
    definitions: Mapping[str, Any] = schema.get("$defs", {})
    raw = tuple(error["loc"])
    on_key = raw[-1:] == ("[key]",)  # pydantic's mark for an error in a dict's key, not in its value
    loc, node, at_union = _walk(schema, raw[:-1] if on_key else raw, definitions)
    kind, given = error["type"], error.get("input")
    if on_key:
        message = error["msg"]
        return _path(loc), f"not a valid key: {message[:1].lower() + message[1:]}", False
    if at_union:
        return _path(loc), f"expected {_describe(node, definitions)}, got {_kind(_value_at(converted, loc))}", True
    single = _single(node, definitions)
    discriminator: Mapping[str, Any] = single.get("discriminator", {})
    label = discriminator.get("propertyName")
    if kind == "extra_forbidden":
        text = "unknown argument" + _hint(_closest_name(str(loc[-1]), model, loc[:-1], converted))
    elif kind == "missing":
        text = "required argument missing"
    elif kind == "union_tag_not_found" and isinstance(label, str):
        loc, text = (*loc, label), "required argument missing"
    elif kind == "union_tag_invalid" and isinstance(label, str):
        tags = [str(tag) for tag in discriminator.get("mapping", {})]
        hints = _label_metadata(model, loc, converted)
        loc = (*loc, label)
        text = _not_one_of(_value_at(converted, loc), tags, hints)
    elif kind in ("enum", "literal_error"):
        allowed = [str(v) for v in single.get("enum", [single.get("const")]) if v is not None]
        text = _not_one_of(given, allowed, _annotation_at(model, loc, converted)[1])
    elif kind in ("too_short", "too_long") and single.get("type") == "array":
        text = f"expected {_count(single, definitions)}, got {error.get('ctx', {}).get('actual_length', '?')}"
    elif kind.endswith("_type") or kind in ("model_attributes_type", "is_instance_of"):
        text = f"expected {_describe(node, definitions)}, got {_kind(given)}"
    elif kind == "json_invalid":
        return "", "the arguments are nested too deeply", False
    else:
        message = error["msg"]
        text = message[:1].lower() + message[1:]
    return _path(loc), text, False


def _not_one_of(given: object, allowed: list[str], metadata: list[object]) -> str:
    if isinstance(given, str):
        return f"{given!r} is not one of {', '.join(allowed)}" + _hint(_closest_value(given, allowed, metadata))
    return f"expected one of {', '.join(allowed)}, got {_kind(given)}"


def _walk(schema: Mapping[str, Any], loc: Loc, definitions: Mapping[str, Any]) -> tuple[Loc, Mapping[str, Any], bool]:
    """Follow a pydantic error location through the schema, dropping pydantic's union tags. Returns the location in
    the arguments, the schema node there, and whether it stopped at a union that names no branch."""
    node = _resolve(schema, definitions)
    clean: list[int | str] = []
    parts = list(loc)
    while parts:
        branches = node.get("anyOf") or node.get("oneOf") or []
        real = [b for b in branches if _resolve(b, definitions).get("type") != "null"]
        if len(real) == 1 and len(branches) > 1:
            node = _resolve(real[0], definitions)
            continue
        if len(real) > 1:
            mapping = node.get("discriminator", {}).get("mapping", {})
            if parts[0] in mapping:
                node = _resolve({"$ref": mapping[parts.pop(0)]}, definitions)
                continue
            return tuple(clean), node, True
        part = parts.pop(0)
        if isinstance(part, int):
            prefix = node.get("prefixItems", [])
            node = _resolve(prefix[part] if part < len(prefix) else node.get("items"), definitions)
        else:
            node = _resolve(_entry(part, node), definitions)
        clean.append(part)
    return tuple(clean), node, False


def _single(node: Mapping[str, Any], definitions: Mapping[str, Any]) -> Mapping[str, Any]:
    """The one non-null branch of an optional field, or the node itself."""
    branches = [b for b in node.get("anyOf", ()) if _resolve(b, definitions).get("type") != "null"]
    return _resolve(branches[0], definitions) if len(branches) == 1 else node


def _describe(node: Mapping[str, Any], definitions: Mapping[str, Any]) -> str:
    branches = node.get("anyOf") or node.get("oneOf")
    if branches:
        return " or ".join(dict.fromkeys(_describe(_resolve(b, definitions), definitions) for b in branches))
    kind = node.get("type")
    if kind == "array" and node.get("minItems") is not None and node.get("minItems") == node.get("maxItems"):
        return f"an array of {_count(node, definitions)}"
    if "enum" in node and kind is None:
        return "one of " + ", ".join(str(v) for v in node["enum"])
    return {
        "number": f"a number{_unit(node)}",
        "integer": f"an integer{_unit(node)}",
        "string": "a string",
        "boolean": "true or false",
        "array": "an array",
        "object": "an object",
        "null": "null",
    }.get(kind if isinstance(kind, str) else "", "a valid value")


def _unit(node: Mapping[str, Any]) -> str:
    unit = node.get(UNIT_KEY)
    return f" in {unit}" if isinstance(unit, str) and unit != DIMENSIONLESS else ""


def _count(node: Mapping[str, Any], definitions: Mapping[str, Any]) -> str:
    low, high = node.get("minItems"), node.get("maxItems")
    item = _resolve(node.get("items"), definitions).get("type")
    noun = {"integer": "integers", "number": "numbers", "string": "strings", "boolean": "booleans"}.get(
        str(item), "items"
    )
    if low is not None and low == high:
        return f"{low} {noun}"
    if low is not None and high is not None:
        return f"{low} to {high} {noun}"
    return f"at least {low} {noun}" if low is not None else f"at most {high} {noun}"


def _kind(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, int | float):
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list | tuple):
        return "an array"
    return "an object" if isinstance(value, Mapping) else "a value of another kind"


def _value_at(value: object, loc: Loc) -> object:
    for part in loc:
        if isinstance(value, Mapping) and part in value:
            value = value[part]
        elif isinstance(value, list) and isinstance(part, int) and part < len(value):
            value = value[part]
        else:
            return None
    return value


def _path(loc: Loc) -> str:
    path = ""
    for part in loc:
        path += f"[{part}]" if isinstance(part, int) else f".{part}" if path else str(part)
    return path


def _hint(suggestion: str | None) -> str:
    return f"; did you mean {suggestion}?" if suggestion else ""


# Suggestions: named in the refusal, never applied (D10)


def _closest_name(name: str, model: type[BaseModel], parent: Loc, arguments: object) -> str | None:
    target, _ = _annotation_at(model, parent, arguments)
    if not (isinstance(target, type) and issubclass(target, BaseModel)):
        return None
    fields = _fields(target)
    for field_name, info in fields.items():
        if any(name.casefold() in hints.names for hints in _hints(_field_metadata(info), NameHints)):
            return field_name
    for normalise in (str.lower, _squash):
        matches = [field for field in fields if normalise(field) == normalise(name)]
        if matches:
            return matches[0]
    close = difflib.get_close_matches(_squash(name), [_squash(f) for f in fields], n=1, cutoff=NAME_CUTOFF)
    return next((f for f in fields if close and _squash(f) == close[0]), None)


def _closest_value(given: str, allowed: list[str], metadata: list[object]) -> str | None:
    for hints in _hints(metadata, ValueHints):
        if hints.hints.get(given.casefold()) in allowed:
            return hints.hints[given.casefold()]
    close = difflib.get_close_matches(given, allowed, n=1, cutoff=NAME_CUTOFF)
    return close[0] if close else None


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _fields(model: type[BaseModel]) -> dict[str, FieldInfo]:
    """A model's fields by the name a call uses: the alias, where a field has one, since pydantic validates by alias
    and the schema the model sees is written by alias."""
    return {_wire(name, info): info for name, info in model.model_fields.items()}


def _wire(name: str, info: FieldInfo) -> str:
    return info.validation_alias if isinstance(info.validation_alias, str) else info.alias or name


def _field(model: type[BaseModel], name: str) -> FieldInfo | None:
    return _fields(model).get(name) or model.model_fields.get(name)


def _field_metadata(info: FieldInfo) -> list[object]:
    """A field's own annotations, with its union's label as a ``Discriminator`` when the field sets one."""
    found: list[object] = list(info.metadata)
    if isinstance(info.discriminator, str):
        found.append(Discriminator(info.discriminator))
    return _metadata(info.annotation, found)


def _annotation_at(model: type[BaseModel], loc: Loc, arguments: object) -> tuple[object, list[object]]:
    """The type at this location of a call's arguments, and the annotations gathered on the way there since the
    last model field, so that hints on a list or dict field cover its items. A labelled union stands for the branch
    its label in the arguments names (owner's decision 18)."""
    annotation: object = model
    metadata: list[object] = []
    value = arguments
    for part in loc:
        base = _branch(_base(annotation), metadata, value)
        origin = get_origin(base)
        if isinstance(base, type) and issubclass(base, BaseModel) and isinstance(part, str):
            info = _field(base, part)
            if info is None:
                return None, []
            annotation, metadata = info.annotation, _field_metadata(info)
        elif origin is dict and isinstance(part, str):
            annotation = get_args(base)[1] if get_args(base) else None
            metadata = _metadata(annotation, metadata)
        elif origin in (list, set, frozenset, tuple) and isinstance(part, int):
            arguments_of = get_args(base)
            if origin is tuple and arguments_of and arguments_of[-1] is not Ellipsis:
                annotation = arguments_of[part] if part < len(arguments_of) else None
            else:
                annotation = arguments_of[0] if arguments_of else None
            metadata = _metadata(annotation, metadata)
        else:
            return None, []
        value = _value_at(value, (part,))
    return _branch(_base(annotation), metadata, value), metadata


def _branch(base: object, metadata: list[object], value: object) -> object:
    """The model in a labelled union whose label is the value's; the type itself if it is no such union, or if the
    value names no branch."""
    label = _label_name(metadata)
    if label is None or get_origin(base) not in (Union, types.UnionType) or not isinstance(value, Mapping):
        return base
    for member in _models_in(base):
        info = _field(member, label)
        given = value.get(_wire(label, info)) if info is not None else None
        if info is not None and isinstance(given, str) and given in (_allowed(info.annotation) or ()):
            return member
    return base


def _label_name(metadata: list[object]) -> str | None:
    """The label field a union's annotations name, innermost first; None if they name none, or name a function."""
    for item in reversed(metadata):
        found = item.discriminator if isinstance(item, FieldInfo | Discriminator) else None
        if isinstance(found, Discriminator):
            found = found.discriminator
        if found is not None:
            return found if isinstance(found, str) else None
    return None


def _label_metadata(model: type[BaseModel], loc: Loc, arguments: object) -> list[object]:
    """The annotations of the label field in every branch of the labelled union at this location, so that a value
    hint on a label can suggest a branch."""
    union, metadata = _annotation_at(model, loc, arguments)
    label = _label_name(metadata)
    if label is None:
        return []
    return [item for member in _models_in(union) if (info := _field(member, label)) for item in _field_metadata(info)]


def _base(annotation: object) -> object:
    """The type under ``Annotated`` and an optional's ``None``."""
    while True:
        if get_origin(annotation) is Annotated:
            annotation = get_args(annotation)[0]
        elif get_origin(annotation) in (Union, types.UnionType):
            real = [a for a in get_args(annotation) if a is not type(None)]
            if len(real) != 1:
                return annotation
            annotation = real[0]
        else:
            return annotation


def _metadata(annotation: object, start: list[object]) -> list[object]:
    """``start`` plus the metadata of every ``Annotated`` layer of the annotation, through an optional's ``None``."""
    found = list(start)
    while True:
        if get_origin(annotation) is Annotated:
            found += list(getattr(annotation, "__metadata__", ()))
            annotation = get_args(annotation)[0]
        elif get_origin(annotation) in (Union, types.UnionType):
            real = [a for a in get_args(annotation) if a is not type(None)]
            if len(real) != 1:
                return found
            annotation = real[0]
        else:
            return found


def _hints[T](metadata: list[object], kind: type[T]) -> list[T]:
    return [item for item in metadata if isinstance(item, kind)]


# The registry's check of hints (plan, M1): a hint the refusal can never use is refused


def hint_problems(model: type[BaseModel]) -> list[str]:
    """Hints that can never fire: a value hint naming a value that is not allowed where it stands, or standing where
    no values are listed; a name hint that is, in any case, the name of another field or a hint of an earlier one."""
    problems: list[str] = []
    seen: set[type[BaseModel]] = set()

    def visit(current: type[BaseModel], prefix: str) -> None:
        if current in seen:
            return
        seen.add(current)
        fields = _fields(current)
        hinted: set[str] = set()
        for name, info in fields.items():
            path = f"{prefix}.{name}" if prefix else name
            metadata = _field_metadata(info)
            others = {field.casefold() for field in fields if field != name}
            for name_hints in _hints(metadata, NameHints):
                for n in name_hints.names:
                    if n in others:
                        problems.append(f"{path}: the name hint {n!r} is another field")
                    elif n in hinted:
                        problems.append(f"{path}: the name hint {n!r} is already a hint of another field")
                    hinted.add(n)
            allowed = _allowed(info.annotation)
            for value_hints in _hints(metadata, ValueHints):
                problems.extend(
                    f"{path}: the value hint names {v!r}, which is not an allowed value here"
                    for v in value_hints.hints.values()
                    if allowed is None or v not in allowed
                )
            for inner in _models_in(info.annotation):
                visit(inner, path)

    visit(model, "")
    return problems


def _allowed(annotation: object) -> set[str] | None:
    """The allowed values of an enum or literal type, alone or as the items of a container; None if none are listed."""
    base = _base(annotation)
    origin = get_origin(base)
    if origin in (list, set, frozenset, tuple, dict):
        arguments = [a for a in get_args(base) if a is not Ellipsis]
        return _allowed(arguments[-1]) if arguments else None
    if isinstance(base, type) and issubclass(base, Enum):
        return {str(member.value) for member in base}
    if origin is Literal:
        return {str(value.value) if isinstance(value, Enum) else str(value) for value in get_args(base)}
    return None


def _models_in(annotation: object) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [model for argument in get_args(annotation) for model in _models_in(argument)]
