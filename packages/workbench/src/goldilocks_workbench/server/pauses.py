"""The pause and card protocol (plan, M2: "the pause and card protocol (pause ID, kind, typed payload; CatMaster-style
strict validator; text typed at a pending card counts as a rejection with feedback)"; D3; D31).

- **A pause** is LangGraph's ``interrupt()`` with a typed value: ``pause(kind, payload)`` validates the payload against
  its kind, interrupts with ``{"kind": ..., "payload": ...}`` and the kind's answer model as ``response_schema``, and
  returns the answer as that model. Its ID is LangGraph's interrupt ID, which stays the same across restarts (S4).
- **A card** shows every pending pause of a thread (``cards``): ID, kind, payload and the answer's JSON Schema. A pause
  whose value is not a typed pause is refused as ``untyped_pause``, never shown as something it is not.
- **A strict check of every answer** before anything resumes (``check_answer``): the answer must fit the kind's model in
  Pydantic's strict mode on its JSON, with no field the model does not name and no conversion ("1" is not 1), and every
  problem is reported at once. This is the strict path of CatMaster's validator (the plan's code-review candidates,
  "Cards and approvals"; design only, D23); LangGraph's own check of a ``response_schema`` answer is lax (S4, item 4),
  so the server's check comes first and the run never sees an answer that failed it.
- **A pause ID must be pending** (``server.conversations``): LangGraph does not refuse an answer for a pause that is
  not pending (S4, item 5), so the server checks it under the thread's lock, so that two answers for one pause cannot
  both pass.
- **Text typed at a pending card is a rejection with feedback** (``rejection``): every pending pause of the thread is
  answered with its kind's rejection carrying the text, and the text becomes no new message, so no tool call is left
  without an answer (the orphan repair's source, ``middleware.carried``). A kind that cannot be rejected (none yet)
  would refuse the text.

Two kinds come with the kit: ``confirm`` (approve, edit or reject a proposed step; the shape A1's human-in-the-loop
cards take) and ``choose`` (pick one of the options a tool offers, D3's "Choosing ... the user's choice comes back as
the tool's result"). Modules add their own kinds to ``PauseKinds``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from langgraph.types import Interrupt, interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from goldilocks_workbench.server.frames import PauseCard

_STRICT = ConfigDict(extra="forbid", frozen=True, strict=True)
FEEDBACK_LENGTH: Final = 4000


@dataclass(frozen=True)
class PauseKind:
    """A kind of pause: its payload's model, its answer's model and, if it can be rejected, the answer that rejects
    it with the user's words."""

    name: str
    payload: type[BaseModel]
    answer: type[BaseModel]
    reject: Any = None
    """``Callable[[str], BaseModel]``: the answer that rejects this pause with feedback; None if it cannot be."""


# The kit's two kinds.


class ConfirmPayload(BaseModel):
    model_config = _STRICT
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=4000)
    arguments: dict[str, Any] = Field(default_factory=dict)
    """What would run, as the user may edit it."""
    editable: bool = False


class ConfirmAnswer(BaseModel):
    model_config = _STRICT
    decision: Literal["approve", "edit", "reject"]
    arguments: dict[str, Any] | None = None
    """The edited arguments; only with ``edit``."""
    feedback: str | None = Field(default=None, max_length=FEEDBACK_LENGTH)

    @model_validator(mode="after")
    def _arguments_with_edit_only(self) -> ConfirmAnswer:
        if (self.decision == "edit") != (self.arguments is not None):
            raise ValueError("arguments are given with 'edit', and only with it")
        return self


class Option(BaseModel):
    model_config = _STRICT
    id: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=400)


class ChoosePayload(BaseModel):
    model_config = _STRICT
    question: str = Field(min_length=1, max_length=1000)
    options: tuple[Option, ...] = Field(min_length=1)


class ChooseAnswer(BaseModel):
    model_config = _STRICT
    choice: str | None
    """An option's ID, or None for none of them."""
    feedback: str | None = Field(default=None, max_length=FEEDBACK_LENGTH)


CONFIRM: Final = PauseKind(
    "confirm", ConfirmPayload, ConfirmAnswer, lambda text: ConfirmAnswer(decision="reject", feedback=text)
)
CHOOSE: Final = PauseKind("choose", ChoosePayload, ChooseAnswer, lambda text: ChooseAnswer(choice=None, feedback=text))


@dataclass(frozen=True)
class PauseKinds:
    """The kinds a server knows, by name."""

    kinds: Mapping[str, PauseKind] = field(default_factory=lambda: {CONFIRM.name: CONFIRM, CHOOSE.name: CHOOSE})

    def with_kinds(self, more: Iterable[PauseKind]) -> PauseKinds:
        added = {kind.name: kind for kind in more}
        clash = sorted(set(added) & set(self.kinds))
        if clash:
            raise ValueError(f"pause kinds already known: {', '.join(clash)}")
        return PauseKinds({**self.kinds, **added})

    def get(self, name: str) -> PauseKind | None:
        return self.kinds.get(name)


class UntypedPause(ValueError):
    """A pending pause whose value is not ``{"kind": <known kind>, "payload": <its payload>}``."""


class AnswerRefused(ValueError):
    """An answer that does not fit its pause, with every problem."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = tuple(problems)


def pause(kind: PauseKind, payload: BaseModel) -> Any:
    """Pause the run at a card of this kind and return the user's answer as the kind's answer model. Called inside a
    node or a tool; LangGraph runs the node again from its start when the run resumes, so nothing before this call
    may have an effect that must not repeat (plan, owner's decision 21)."""
    if not isinstance(payload, kind.payload):
        raise TypeError(f"a {kind.name!r} pause takes a {kind.payload.__name__}")
    value = {"kind": kind.name, "payload": payload.model_dump(mode="json")}
    return interrupt(value, response_schema=kind.answer)


def card(pending: Interrupt, kinds: PauseKinds) -> PauseCard:
    """The card of one pending pause; ``UntypedPause`` if its value is not a typed pause of a known kind."""
    value = pending.value
    if not isinstance(value, Mapping) or set(value) != {"kind", "payload"}:
        raise UntypedPause(f"pause {pending.id} has no typed value")
    kind = kinds.get(str(value["kind"]))
    if kind is None:
        raise UntypedPause(f"pause {pending.id} is of an unknown kind {value['kind']!r}")
    try:
        payload = kind.payload.model_validate_json(json.dumps(value["payload"]))
    except (ValidationError, TypeError, ValueError) as error:
        raise UntypedPause(f"pause {pending.id}'s payload does not fit {kind.name!r}") from error
    return PauseCard(
        pause_id=pending.id,
        kind=kind.name,
        payload=payload.model_dump(mode="json"),
        answer_schema=kind.answer.model_json_schema(),
    )


def cards(pending: Sequence[Interrupt], kinds: PauseKinds) -> tuple[PauseCard, ...]:
    return tuple(card(item, kinds) for item in pending)


def check_answer(pause_card: PauseCard, answer: Any, kinds: PauseKinds) -> dict[str, Any]:
    """The answer, checked strictly against its pause's kind, as the JSON the run resumes with; ``AnswerRefused``
    with every problem otherwise."""
    kind = kinds.get(pause_card.kind)
    if kind is None:
        raise AnswerRefused([f"the pause's kind {pause_card.kind!r} is not known here"])
    try:
        text = json.dumps(answer, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise AnswerRefused(["answer: not JSON"]) from error
    try:
        # JSON mode, so that a JSON array fits a tuple; strict, so that nothing else is converted.
        checked = kind.answer.model_validate_json(text, strict=True)
    except ValidationError as error:
        raise AnswerRefused([_problem(item) for item in error.errors(include_url=False)]) from error
    resumed: dict[str, Any] = checked.model_dump(mode="json")
    return resumed


def rejection(pause_card: PauseCard, feedback: str, kinds: PauseKinds) -> dict[str, Any]:
    """The answer that rejects this pause with the user's words; ``AnswerRefused`` if its kind cannot be rejected."""
    kind = kinds.get(pause_card.kind)
    if kind is None or kind.reject is None:
        raise AnswerRefused([f"a {pause_card.kind!r} pause cannot be answered with text"])
    answer: BaseModel = kind.reject(feedback[:FEEDBACK_LENGTH])
    return check_answer(pause_card, answer.model_dump(mode="json"), kinds)


def _problem(item: Mapping[str, Any]) -> str:
    where = ".".join(str(part) for part in item.get("loc", ())) or "answer"
    return f"{where}: {item.get('msg', 'invalid')}"
