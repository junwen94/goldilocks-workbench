"""Output caps: what a tool call returns to the model fits the tool's cap, as valid JSON, with a pointer to the full
result (plan, M1; D10; owner's decision 22).

A result over its cap is cut, never cut off: ToolUniverse searches for the items of a list that fit, largest list
first, and keeps the full result elsewhere (``src/tooluniverse/smcp.py:163-292`` @7bd560b, design only), but its last
resort wraps the head of the serialised text in a string. Here every step leaves valid JSON whose remaining parts keep
the types their schema gives them, and the marker names everything left out, required fields included. Until the
document fits:

1. a list keeps its first items and a map (an object whose keys are data) its first entries, at least one, the
   largest sequence first;
2. a string of more than 200 characters keeps its head, at least 100 characters, and ends with "…", the largest
   first; shorter strings, such as IDs and names, are never cut;
3. what is left is left out one piece at a time, strings before anything else, the largest first, but the last piece
   to go is the smallest of its kind that is enough: a field of an object, the last item of a list, the last entry of
   a map. Of equal pieces, the last goes first.

A record that carries its own unit, ``Value`` or ``Uncertainty``, and a tuple are kept whole or left out whole, never
cut inside (D10: every number carries its unit). Under a union without a label, a record is read as the first branch
whose required fields it has and whose fields it does not exceed. The document is ``{"result": {...}, "truncated":
{...}}``: the marker lists the cuts, says where the full result is kept and what to do next. Its list of cuts keeps
those that fit and ends with "N more cuts not listed", so the last resort is the floor, ``{"result": {}, "truncated":
{...}}``, and the registry refuses a cap below ``MINIMUM_CAP``. An error envelope over its cap keeps its first
problems and says how many are not shown (``problems_not_shown``).

Sizes are counted by ``estimate_tokens`` (owner's decisions 15 and 22). In compact JSON every value is bounded by
punctuation, so a document's estimate is the sum of its parts', and each step is counted without serialising the
document again; the finished document is estimated once more as a whole. A list or map is read only until the items
read add up to more than the cap, and a string up to 64 times the cap: only heads are kept, and a sequence's items are
weighed before anything inside them is cut, so what lies beyond could never be shown. The tree is walked with explicit
stacks, so a deeply nested result is cut like any other.
"""

from __future__ import annotations

import heapq
import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum, auto
from itertools import islice
from typing import Any, Final

from goldilocks_workbench.budgets import estimate_tokens, load_budgets
from goldilocks_workbench.contracts.errors import ErrorEnvelope
from goldilocks_workbench.contracts.values import CARRIES_UNIT_KEY

CUT_STRINGS_LONGER_THAN: Final = 200
STRING_KEEPS: Final = 100
ENTRY_LIMIT: Final = 120
"""The longest entry in the marker's list of cuts, in characters."""
ELLIPSIS: Final = "\u2026"

RUN_AGAIN: Final = (
    "Use what is shown. The same call gives the same cut; to see more, call with arguments that ask for less, if any."
)
DO_NOT_REPEAT: Final = "Use what is shown. Do not call the tool again for what was cut; tell the user what was cut."
TOO_LARGE: Final = {
    "error": {
        "kind": "error_too_large",
        "retriable": False,
        "next_steps": "Tell the user what happened; do not call this tool again with the same arguments.",
        "message": "The tool's error was too large to show.",
    }
}


def dumps(value: Any) -> str:
    """The JSON the model gets: compact, non-ASCII as it is, refusing numbers that are not finite."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def tokens(value: Any) -> int:
    return estimate_tokens(dumps(value))


@dataclass(frozen=True, slots=True)
class Capped:
    """The JSON the model gets and, if it was cut, where the full result is kept."""

    content: str
    truncated: bool = False
    full_result: str | None = None


def next_steps(*, run_again: bool) -> str:
    """What the model is told to do with a cut result: a read-only tool may be asked for less, any other never runs
    again for it (D10, no second call; owner's decision 15)."""
    return RUN_AGAIN if run_again else DO_NOT_REPEAT


def cap_result(
    data: Mapping[str, Any],
    content: str,
    *,
    schema: Mapping[str, Any],
    cap: int,
    run_again: bool,
    keep: Callable[[], str | None],
) -> Capped:
    """``content``, the serialised ``{"result": data}``, if it fits ``cap``; otherwise the result cut to fit, after
    ``keep`` has kept the full content and given its reference, or None."""
    if estimate_tokens(content) <= cap:
        return Capped(content)
    if not isinstance(data, dict):
        raise TypeError("a result is a JSON object")
    reference = keep()
    steps = next_steps(run_again=run_again)
    return Capped(_Cutter(data, schema, cap, reference, steps).cut(), truncated=True, full_result=reference)


def cap_error(message: Mapping[str, Any], cap: int) -> str:
    """The serialised ``{"error": ...}``, its problems, message and next steps cut, in that order, if it is over."""
    content = dumps(message)
    if estimate_tokens(content) <= cap:
        return content
    error = dict(message["error"])
    problems = list(error.pop("problems", ()))

    def fits(trial: dict[str, Any]) -> bool:
        return estimate_tokens(dumps({"error": trial})) <= cap

    if problems:
        error["problems"] = []
        error["problems_not_shown"] = len(problems)
        shown = _most(0, len(problems), lambda k: fits(_shown(error, problems, k)))
        if shown is not None:
            return dumps({"error": _shown(error, problems, shown)})
    for key, least in (("message", 0), ("next_steps", 1)):
        text = error.get(key)
        if isinstance(text, str):
            shortened = _shortened(error, key, text, least, fits)
            if fits(shortened):
                return dumps({"error": shortened})
            error = shortened
    return dumps(TOO_LARGE)


def envelope_content(envelope: ErrorEnvelope, cap: int | None = None) -> str:
    """The JSON the model gets for an error, within ``cap`` tokens (default: budgets.toml's output cap)."""
    return cap_error(envelope.to_message(), load_budgets().tool_results.output_cap if cap is None else cap)


def result_content(data: Any) -> str:
    """The JSON of a whole result: compact, non-ASCII as it is, refusing numbers that are not finite."""
    return dumps({"result": data})


def floor_tokens(reference: str | None, steps: str) -> int:
    """The estimate of the smallest document a cut result can be, with this reference and these next steps."""
    return tokens(_document({}, [f"{10**12} more cuts not listed"], reference, steps))


def _shortened(
    error: dict[str, Any], key: str, text: str, least: int, fits: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    """The error with as much of one text as fits, or with the least of it."""
    length = _most(least, len(text) - 1, lambda m: fits(_cut(error, key, text, m)))
    return _cut(error, key, text, least if length is None else length)


def _shown(error: dict[str, Any], problems: list[Any], k: int) -> dict[str, Any]:
    return {**error, "problems": problems[:k], "problems_not_shown": len(problems) - k}


def _cut(error: dict[str, Any], key: str, text: str, length: int) -> dict[str, Any]:
    if length <= 0 and key == "message":
        return {name: value for name, value in error.items() if name != key}
    return {**error, key: text[:length] + ELLIPSIS}


def _most(low: int, high: int, fits: Callable[[int], bool]) -> int | None:
    """The largest n in [low, high] for which ``fits`` holds, ``fits`` growing false as n grows; None if none."""
    if high < low or not fits(low):
        return None
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low


def _document(result: Any, cuts: list[str], reference: str | None, steps: str) -> dict[str, Any]:
    return {"result": result, "truncated": {"cuts": cuts, "full_result": reference, "next_steps": steps}}


class Kind(Enum):
    LEAF = auto()
    """A number, a boolean, null, a short string, a record with a unit or a tuple: kept whole or left out whole."""
    STRING = auto()
    LIST = auto()
    MAP = auto()
    OBJECT = auto()


SEQUENCES: Final = (Kind.LIST, Kind.MAP)
CONTAINERS: Final = (Kind.LIST, Kind.MAP, Kind.OBJECT)


@dataclass(eq=False, slots=True)
class _Node:
    kind: Kind
    key: str | int | None
    """The node's key in its parent object or map, or its index in its parent list."""
    parent: _Node | None
    order: int
    """The node's place in document order."""
    value: Any = None
    """A leaf's value, or a string's text as far as it was read."""
    keys: list[str] = field(default_factory=list)
    children: list[_Node] = field(default_factory=list)
    key_tokens: list[int] = field(default_factory=list)
    kept: int = 0
    """Items, entries or characters kept."""
    total: int = 0
    """Items, entries or characters in the result."""
    read: int = 0
    """The estimate of the items or entries read so far, while the tree is built."""
    index: int = 0
    """The node's place among its parent's children."""
    dropped: bool = False
    size: int = 0


class _Cutter:
    def __init__(
        self, data: dict[str, Any], schema: Mapping[str, Any], cap: int, reference: str | None, steps: str
    ) -> None:
        self.definitions: Mapping[str, Any] = schema.get("$defs", {})
        self.cap = cap
        self.reference = reference
        self.steps = steps
        self.count = 0
        self.root = self._build(data, schema)
        room = cap - floor_tokens(reference, steps)
        self.budget = 2 + room - max(0, room - 2) // 8

    def cut(self) -> str:
        for _ in range(8):
            self._shorten_all(SEQUENCES, 2)
            self._shorten_all((Kind.STRING,), STRING_KEEPS + 1)
            self._leave_out()
            content = self._listed()
            if content is not None:
                return content
            self.budget -= 16
        return dumps(_document({}, [_not_listed(max(1, len(self._cuts())))], self.reference, self.steps))

    # Building the tree, with the size of every node, depth first with an explicit stack.

    def _build(self, data: dict[str, Any], schema: Mapping[str, Any]) -> _Node:
        root, items = self._open(data, schema, None, None)
        assert items is not None
        stack: list[tuple[_Node, Iterator[tuple[str | int, Any, Any]]]] = [(root, items)]
        while stack:
            node, items = stack[-1]
            full = node.kind in SEQUENCES and node.children and node.read > self.cap
            entry = None if full else next(items, None)
            if entry is None:
                stack.pop()
                if node.kind is not Kind.OBJECT:
                    node.kept = len(node.children)
                node.size = self._size(node)
                if stack:
                    self._count_in(node)
                continue
            key, value, child_schema = entry
            child, child_items = self._open(value, child_schema, key, node)
            child.index = len(node.children)
            node.children.append(child)
            if node.kind is not Kind.LIST:
                node.keys.append(str(key))
                node.key_tokens.append(tokens(str(key)) + 1)
            if child_items is None:
                child.size = self._size(child)
                self._count_in(child)
            else:
                stack.append((child, child_items))
        return root

    def _count_in(self, child: _Node) -> None:
        parent = child.parent
        assert parent is not None
        parent.read += child.size + (parent.key_tokens[child.index] if parent.kind is not Kind.LIST else 0) + 1

    def _open(
        self, value: Any, schema: Any, key: str | int | None, parent: _Node | None
    ) -> tuple[_Node, Iterator[tuple[str | int, Any, Any]] | None]:
        """A node for the value and, for a container, its entries with their schemas, read lazily."""
        schema = self._resolve(schema, value)
        self.count += 1
        order = self.count
        if isinstance(value, dict) and not schema.get(CARRIES_UNIT_KEY):
            properties = schema.get("properties")
            extra = _extra(schema)
            if isinstance(properties, Mapping):
                node = _Node(Kind.OBJECT, key, parent, order, total=len(value))
                node.kept = node.total
                return node, ((k, v, properties.get(k, extra)) for k, v in value.items())
            node = _Node(Kind.MAP, key, parent, order, total=len(value))
            return node, ((k, v, extra) for k, v in islice(value.items(), self.cap))
        if isinstance(value, list) and "prefixItems" not in schema:
            node = _Node(Kind.LIST, key, parent, order, total=len(value))
            items = schema.get("items", {})
            return node, ((i, v, items) for i, v in enumerate(islice(value, self.cap)))
        if isinstance(value, str) and len(value) > CUT_STRINGS_LONGER_THAN:
            text = value[: 64 * self.cap]
            return _Node(Kind.STRING, key, parent, order, value=text, kept=len(text), total=len(value)), None
        return _Node(Kind.LEAF, key, parent, order, value=value), None

    def _resolve(self, schema: Any, value: Any) -> Mapping[str, Any]:
        """The schema the value is under, following references and choosing a union's branch."""
        for _ in range(64):
            if not isinstance(schema, Mapping):
                return {}
            reference = schema.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                schema = self.definitions.get(reference.removeprefix("#/$defs/"), {})
                continue
            branches = schema.get("anyOf") or schema.get("oneOf")
            if isinstance(branches, list):
                schema = self._branch(branches, schema.get("discriminator"), value)
                continue
            parts = schema.get("allOf")
            if isinstance(parts, list) and len(parts) == 1:
                schema = parts[0]
                continue
            return schema
        return {}

    def _branch(self, branches: list[Any], discriminator: Any, value: Any) -> Any:
        if isinstance(discriminator, Mapping) and isinstance(value, dict):
            label = value.get(discriminator.get("propertyName", ""))
            mapping = discriminator.get("mapping", {})
            if isinstance(label, str) and isinstance(mapping, Mapping) and label in mapping:
                return {"$ref": mapping[label]}
        for branch in branches:
            if _fits_type(self._resolve(branch, value), value):
                return branch
        return {}

    def _size(self, node: _Node) -> int:
        if node.kind is Kind.LEAF:
            return tokens(node.value)
        if node.kind is Kind.STRING:
            return tokens(_text(node, node.kept))
        return self._container(node, node.kept)

    def _container(self, node: _Node, kept: int) -> int:
        if node.kind is Kind.LIST:
            sizes = [child.size for child in node.children[:kept]]
        elif node.kind is Kind.MAP:
            sizes = [k + child.size for k, child in zip(node.key_tokens[:kept], node.children[:kept], strict=True)]
        else:
            pairs = zip(node.key_tokens, node.children, strict=True)
            sizes = [k + child.size for k, child in pairs if not child.dropped]
        return 2 + max(len(sizes) - 1, 0) + sum(sizes)

    def _resize(self, node: _Node) -> None:
        change = self._size(node) - node.size
        walker: _Node | None = node
        while walker is not None:
            walker.size += change
            walker = walker.parent

    def _walk(self) -> Iterator[_Node]:
        """The nodes still shown, in document order."""
        stack = [self.root]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(_children_shown(node)))

    def _is_shown(self, node: _Node) -> bool:
        while node.parent is not None:
            parent = node.parent
            if node.dropped or (parent.kind in SEQUENCES and node.index >= parent.kept):
                return False
            node = parent
        return True

    # The three steps, each taking the largest piece first from a heap whose stale entries are skipped.

    def _over(self) -> bool:
        return self.root.size > self.budget

    def _shorten_all(self, kinds: tuple[Kind, ...], least: int) -> None:
        """Shorten the largest sequences (or strings) that have at least ``least`` items (or characters) until the
        document fits; sizes only fall, so an entry whose size changed is pushed again with its new size."""
        heap = [(-n.size, -n.order, n.order, n) for n in self._walk() if n.kind in kinds and n.kept >= least]
        heapq.heapify(heap)
        while heap and self._over():
            size, _, _, node = heapq.heappop(heap)
            if node.kept < least or not self._is_shown(node):
                continue
            if -size != node.size:
                heapq.heappush(heap, (-node.size, -node.order, node.order, node))
                continue
            self._shorten(node)
            if node.kept >= least:
                heapq.heappush(heap, (-node.size, -node.order, node.order, node))

    def _shorten(self, node: _Node) -> None:
        """Keep as much of the sequence or string as fits, or half of it if none fits; never less than the least."""
        rest = self.root.size - node.size
        size: Callable[[int], int]
        if node.kind is Kind.STRING:
            least, size = STRING_KEEPS, lambda kept: tokens(_text(node, kept))
        else:
            least, size = 1, lambda kept: self._container(node, kept)
        kept = _most(least, node.kept - 1, lambda k: rest + size(k) <= self.budget)
        node.kept = kept if kept is not None else max(least, node.kept // 2)
        self._resize(node)

    def _leave_out(self) -> None:
        heap: list[tuple[int, int, int, int, _Node]] = []
        for node in self._walk():
            self._offer(heap, node)
        while heap and self._over():
            entry = heapq.heappop(heap)
            node = entry[-1]
            if not self._fresh(entry):
                continue
            excess = self.root.size - self.budget
            if self._saving(node) > excess:
                # The last piece to go: the smallest of its kind that is enough, rather than the largest.
                enough = [e for e in heap if e[0] == entry[0] and self._fresh(e) and self._saving(e[-1]) >= excess]
                if enough:
                    smallest = max(enough, key=lambda e: (e[1], e[2]))
                    heap.remove(smallest)
                    heap.append(entry)
                    heapq.heapify(heap)
                    node = smallest[-1]
            parent = node.parent
            assert parent is not None
            if parent.kind is Kind.OBJECT:
                node.dropped = True
            else:
                parent.kept -= 1
                if parent.kept:
                    self._offer(heap, parent.children[parent.kept - 1])
            self._resize(parent)
            self._offer(heap, parent)

    def _fresh(self, entry: tuple[int, int, int, int, _Node]) -> bool:
        node = entry[-1]
        return -entry[1] == node.size and self._may_leave_out(node) and self._is_shown(node)

    def _saving(self, node: _Node) -> int:
        """How much smaller the document gets without the node."""
        parent = node.parent
        assert parent is not None
        key = 0 if parent.kind is Kind.LIST else parent.key_tokens[node.index]
        comma = 1 if len(_children_shown(parent)) > 1 else 0
        return node.size + key + comma

    def _offer(self, heap: list[tuple[int, int, int, int, _Node]], node: _Node) -> None:
        if self._may_leave_out(node):
            text = node.kind is Kind.STRING or isinstance(node.value, str)
            heapq.heappush(heap, (0 if text else 1, -node.size, -node.order, node.order, node))

    def _may_leave_out(self, node: _Node) -> bool:
        """Not the root, and bare: a leaf, a string or an emptied container; any field of an object, the last kept
        item or entry of a sequence."""
        parent = node.parent
        if parent is None or node.dropped or not _bare(node):
            return False
        return parent.kind is Kind.OBJECT or node.index == parent.kept - 1

    # The document.

    def _value(self) -> Any:
        values: dict[int, Any] = {}
        for node in reversed(list(self._walk())):
            if node.kind is Kind.LEAF:
                value = node.value
            elif node.kind is Kind.STRING:
                value = _text(node, node.kept)
            elif node.kind is Kind.LIST:
                value = [values.pop(child.order) for child in _children_shown(node)]
            else:
                value = {node.keys[child.index]: values.pop(child.order) for child in _children_shown(node)}
            values[node.order] = value
        return values[self.root.order]

    def _path(self, node: _Node) -> str:
        parts: list[str | int] = []
        while node.parent is not None and node.key is not None:
            parts.append(node.key)
            node = node.parent
        path = ""
        for part in reversed(parts):
            path += f"[{part}]" if isinstance(part, int) else f".{part}" if path else part
            if len(path) > ENTRY_LIMIT:
                break
        return path or "result"

    def _cuts(self) -> list[str]:
        cuts: list[str] = []
        for node in self._walk():
            if node.kind in SEQUENCES and node.kept < node.total:
                what = "items" if node.kind is Kind.LIST else "entries"
                cut = (
                    f"the first {node.kept:,} of {node.total:,} {what}"
                    if node.kept
                    else f"none of its {node.total:,} {what}"
                )
                cuts.append(f"{self._path(node)}: {cut}")
            elif node.kind is Kind.STRING and node.kept < node.total:
                cuts.append(f"{self._path(node)}: the first {node.kept:,} of {node.total:,} characters")
            elif node.kind is Kind.OBJECT:
                left_out = [node.keys[child.index] for child in node.children if child.dropped]
                if left_out:
                    cuts.append(f"{self._path(node)}: left out {', '.join(left_out)}")
        return [cut if len(cut) <= ENTRY_LIMIT else cut[: ENTRY_LIMIT - 1] + ELLIPSIS for cut in cuts]

    def _listed(self) -> str | None:
        """The document with the cuts listed, in order, that fit, or None if even none fit."""
        result, cuts = self._value(), self._cuts()

        def content(listed: list[str]) -> str:
            rest = [_not_listed(len(cuts) - len(listed))] if len(listed) < len(cuts) else []
            return dumps(_document(result, listed + rest, self.reference, self.steps))

        if estimate_tokens(content(cuts)) <= self.cap:
            return content(cuts)
        if estimate_tokens(content([])) > self.cap:
            return None
        listed: list[str] = []
        for cut in cuts:
            if estimate_tokens(content([*listed, cut])) <= self.cap:
                listed.append(cut)
        return content(listed)


def _children_shown(node: _Node) -> list[_Node]:
    """The node's children still shown."""
    if node.kind in SEQUENCES:
        return node.children[: node.kept]
    return [child for child in node.children if not child.dropped]


def _not_listed(count: int) -> str:
    return f"{count:,} more cut{'s' if count > 1 else ''} not listed"


def _text(node: _Node, kept: int) -> str:
    text: str = node.value
    return text[:kept] + ELLIPSIS if kept < node.total else text


def _bare(node: _Node) -> bool:
    """A leaf, a string, or a container with nothing left in it."""
    if node.kind in (Kind.LEAF, Kind.STRING):
        return True
    if node.kind is Kind.OBJECT:
        return all(child.dropped for child in node.children)
    return node.kept == 0


def _extra(schema: Mapping[str, Any]) -> Any:
    extra = schema.get("additionalProperties")
    if isinstance(extra, Mapping):
        return extra
    patterns = schema.get("patternProperties")
    if isinstance(patterns, Mapping) and len(patterns) == 1:
        return next(iter(patterns.values()))
    return {}


def _fits_type(schema: Mapping[str, Any], value: Any) -> bool:
    """Whether the value can be under the schema: for an object, it has the required fields and, unless the schema
    takes extra fields, no others (pydantic writes every field and nothing else)."""
    kind = schema.get("type")
    if isinstance(value, dict):
        properties = schema.get("properties")
        extra = schema.get("additionalProperties")
        if kind not in (None, "object") or (kind is None and properties is None and extra is None):
            return False
        if not isinstance(properties, Mapping):
            return True
        if any(name not in value for name in schema.get("required", ())):
            return False
        return extra is True or isinstance(extra, Mapping) or set(value) <= set(properties)
    if isinstance(value, list):
        return kind == "array"
    if isinstance(value, str):
        return kind == "string"
    if isinstance(value, bool):
        return kind == "boolean"
    if isinstance(value, int | float):
        return kind in ("number", "integer")
    return value is None and kind == "null"


MINIMUM_CAP: Final = max(
    tokens(TOO_LARGE),
    *(floor_tokens("0" * 64, steps) for steps in (RUN_AGAIN, DO_NOT_REPEAT)),
)
"""The smallest output cap a tool may declare: the floor with the longest reference and next steps."""
