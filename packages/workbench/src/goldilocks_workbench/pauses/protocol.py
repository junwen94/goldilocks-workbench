"""The pause and card protocol (plan, M2: "the pause and card protocol (pause ID, kind, typed payload; CatMaster-style
strict validator; text typed at a pending card counts as a rejection with feedback)"; D3; D31).

- **A pause** is LangGraph's ``interrupt()`` with a typed value: ``pause(kind, payload)`` validates the payload against
  its kind, interrupts with ``{"kind": ..., "payload": ...}`` and the answer's JSON Schema, and returns the answer as
  the kind's answer model, checked again there strictly. Its ID is LangGraph's interrupt ID, which stays the same
  across restarts (S4).
- **A pause another library makes**, such as LangChain's ``HumanInTheLoopMiddleware``, whose value is its own, is shown
  by a kind that recognises the value (``PauseKind.recognise``) and turns the checked answer into the value that
  library expects (``PauseKind.resume``); the light agent factory adds such a kind for human-in-the-loop (ada plan,
  A1). A pending pause that no kind recognises is refused as ``untyped_pause``, never shown as something it is not; a
  thread stuck on one can only be deleted, and the check of the form that makes it (A1's tests) is where it is caught.
- **A card** shows every pending pause of a thread (``cards``): ID, kind, payload and the answer's JSON Schema.
- **A strict check of every answer** before anything resumes (``check_answer``): the answer must fit the kind's model in
  Pydantic's strict mode on its JSON, with no field the model does not name and no conversion ("1" is not 1), and
  every problem is reported at once; then the kind's own check against the payload (``PauseKind.check``: a choice must
  be one of the options offered, an edit needs an editable step). This is the strict path of CatMaster's validator
  (the plan's code-review candidates, "Cards and approvals"; design only, D23). LangGraph would check an answer against
  a model ``response_schema`` itself, in Python mode, where a JSON array does not fit a tuple, so ``pause`` gives it
  the JSON Schema only, which LangGraph shows but does not check, and checks the answer as the server did.
- **A pause ID must be pending** (``server.conversations``): LangGraph does not refuse an answer for a pause that is
  not pending (S4, item 5), so the server checks it under the thread's lock, so that two answers for one pause cannot
  both pass.
- **Text typed at a pending card is a rejection with feedback** (``rejection``): every pending pause of the thread is
  answered with its kind's rejection carrying the text, and the text becomes no new message, so no tool call is left
  without an answer (the orphan repair's source, ``middleware.carried``). If a pending pause's kind cannot be rejected,
  the text is refused and nothing runs.

Two kinds come with the kit: ``confirm`` (approve, edit or reject a proposed step) and ``choose`` (pick one of the
options a tool offers, D3's "Choosing ... the user's choice comes back as the tool's result"). Modules add their own
kinds to ``PauseKinds``.

The protocol is a subpackage of its own, below the server and the tool modules, so that a tool or the light agent
pauses without importing the server, whose package reaches the model layer (``changes/2026-11-30-layering/plan.md``,
decision 2). The server shows the cards it builds (``server.frames``, ``server.conversations``).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from langgraph.types import Interrupt, interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

_STRICT = ConfigDict(extra="forbid", frozen=True, strict=True)
FEEDBACK_LENGTH: Final = 32_000
"""The longest feedback, and the longest text a turn takes (``server.app``), so that typed text is never cut."""


class PauseCard(BaseModel):
    """One pending pause: its ID, which is LangGraph's interrupt ID and stays the same across restarts (S4), its kind,
    its typed payload and the JSON Schema of the answer it takes."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    pause_id: str
    kind: str
    payload: dict[str, Any]
    answer_schema: dict[str, Any]


@dataclass(frozen=True)
class PauseKind:
    """A kind of pause: its payload's model, its answer's model and what else it knows about its answers."""

    name: str
    payload: type[BaseModel]
    answer: type[BaseModel]
    reject: Callable[[str], BaseModel] | None = None
    """The answer that rejects this pause with the user's words; None if it cannot be rejected."""
    check: Callable[[BaseModel, BaseModel], list[str]] | None = None
    """The problems of an answer, already of the right shape, against the pause's payload."""
    recognise: Callable[[Any], Mapping[str, Any] | None] | None = None
    """For a pause another library makes: its payload, from the interrupt's value, or None if not this kind's."""
    resume: Callable[[BaseModel], Any] | None = None
    """For such a pause: the value the library expects, from the checked answer; the answer's JSON by default."""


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


def _check_confirm(payload: BaseModel, answer: BaseModel) -> list[str]:
    assert isinstance(payload, ConfirmPayload) and isinstance(answer, ConfirmAnswer)
    if answer.decision == "edit" and not payload.editable:
        return ["decision: this step cannot be edited"]
    return []


def _check_choose(payload: BaseModel, answer: BaseModel) -> list[str]:
    assert isinstance(payload, ChoosePayload) and isinstance(answer, ChooseAnswer)
    offered = [option.id for option in payload.options]
    if answer.choice is not None and answer.choice not in offered:
        return [f"choice: {answer.choice!r} is not one of the options offered ({', '.join(offered)})"]
    return []


CONFIRM: Final = PauseKind(
    "confirm",
    ConfirmPayload,
    ConfirmAnswer,
    reject=lambda text: ConfirmAnswer(decision="reject", feedback=text),
    check=_check_confirm,
)
CHOOSE: Final = PauseKind(
    "choose",
    ChoosePayload,
    ChooseAnswer,
    reject=lambda text: ChooseAnswer(choice=None, feedback=text),
    check=_check_choose,
)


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
    """A pending pause whose value is neither ``{"kind": <known kind>, "payload": <its payload>}`` nor recognised by a
    kind."""


class AnswerRefused(ValueError):
    """An answer that does not fit its pause, with every problem."""

    def __init__(self, problems: Sequence[str], *, rejectable: bool = True) -> None:
        super().__init__("; ".join(problems))
        self.problems = tuple(problems)
        self.rejectable = rejectable


def pause(kind: PauseKind, payload: BaseModel) -> Any:
    """Pause the run at a card of this kind and return the user's answer as the kind's answer model, checked strictly.
    Called inside a node or a tool; LangGraph runs the node again from its start when the run resumes, so nothing
    before this call may have an effect that must not repeat (plan, owner's decision 21)."""
    if not isinstance(payload, kind.payload):
        raise TypeError(f"a {kind.name!r} pause takes a {kind.payload.__name__}")
    value = {"kind": kind.name, "payload": payload.model_dump(mode="json")}
    answer = interrupt(value, response_schema=kind.answer.model_json_schema())
    return kind.answer.model_validate_json(json.dumps(answer, allow_nan=False), strict=True)


def card(pending: Interrupt, kinds: PauseKinds) -> PauseCard:
    """The card of one pending pause; ``UntypedPause`` if no kind knows its value."""
    kind, payload = _kind_and_payload(pending, kinds)
    return PauseCard(
        pause_id=pending.id,
        kind=kind.name,
        payload=payload.model_dump(mode="json"),
        answer_schema=kind.answer.model_json_schema(),
    )


def cards(pending: Sequence[Interrupt], kinds: PauseKinds) -> tuple[PauseCard, ...]:
    return tuple(card(item, kinds) for item in pending)


def check_answer(pause_card: PauseCard, answer: Any, kinds: PauseKinds) -> Any:
    """The value the run resumes with, from an answer checked strictly against its pause's kind and payload;
    ``AnswerRefused`` with every problem otherwise."""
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
    if kind.check is not None:
        problems = kind.check(kind.payload.model_validate_json(json.dumps(pause_card.payload)), checked)
        if problems:
            raise AnswerRefused(problems)
    return kind.resume(checked) if kind.resume is not None else checked.model_dump(mode="json")


def rejection(pause_card: PauseCard, feedback: str, kinds: PauseKinds) -> Any:
    """The value that rejects this pause with the user's words; ``AnswerRefused`` (not rejectable) if its kind cannot
    be rejected."""
    kind = kinds.get(pause_card.kind)
    if kind is None or kind.reject is None:
        raise AnswerRefused([f"a {pause_card.kind!r} pause cannot be answered with text"], rejectable=False)
    try:
        answer = kind.reject(feedback)
    except ValidationError as error:
        raise AnswerRefused([_problem(item) for item in error.errors(include_url=False)]) from error
    return check_answer(pause_card, answer.model_dump(mode="json"), kinds)


def _kind_and_payload(pending: Interrupt, kinds: PauseKinds) -> tuple[PauseKind, BaseModel]:
    value = pending.value
    if isinstance(value, Mapping) and set(value) == {"kind", "payload"}:
        kind = kinds.get(str(value["kind"]))
        if kind is None:
            raise UntypedPause(f"pause {pending.id} is of an unknown kind {value['kind']!r}")
        raw: Any = value["payload"]
    else:
        found = [(kind, kind.recognise(value)) for kind in kinds.kinds.values() if kind.recognise is not None]
        known = [(kind, payload) for kind, payload in found if payload is not None]
        if len(known) != 1:
            raise UntypedPause(f"pause {pending.id} has no typed value that one kind knows")
        kind, raw = known[0]
    try:
        payload = kind.payload.model_validate_json(json.dumps(raw))
    except (ValidationError, TypeError, ValueError) as error:
        raise UntypedPause(f"pause {pending.id}'s payload does not fit {kind.name!r}") from error
    return kind, payload


def _problem(item: Mapping[str, Any]) -> str:
    where = ".".join(str(part) for part in item.get("loc", ())) or "answer"
    return f"{where}: {item.get('msg', 'invalid')}"
