"""The one path every tool call takes (plan, M1; D10): checked, run once, answered in one shape.

``dispatch`` and ``adispatch`` take a registry entry, the call's arguments and its context and return an
``Outcome``: the typed result, or one ``ErrorEnvelope`` for every way a call can fail. The tool must be available,
its arguments must pass ``check_arguments``, and it runs once: the path has no retry, and the model's one rewrite
after a refusal (D9.9) is a new call (plan, owner's decision 15). A raised ``ToolFailure`` and a returned
``ErrorEnvelope`` give the same envelope (ToolUniverse's lacks the returned kind, ``src/tooluniverse/
base_rest_tool.py:232-236`` @7bd560b). A result is always validated against the declared return model and turned
into finite JSON in one guarded step, so a null, a mistyped result, an instance of another class or a subclass's
extra fields never reach the model (plan, M1: "null results refused"; D10: every number carries its unit). A result
is read by alias and by name, and written by alias with its computed fields, as the return schema shows it.

What the model gets fits an output cap (``dispatch.caps``; D10; owner's decision 22): a result over the tool's cap is
cut to valid JSON, and the store the caller gives keeps the full result under a reference (``dispatch.store``); the
``Outcome`` holds the full typed result either way. An envelope the tool raises or returns is held to the tool's cap,
and the path's own envelopes (a refusal, an unavailable tool, a failure) to budgets.toml's, so that a refusal keeps
its problems for the model's one rewrite whatever cap the tool declares. An envelope over its cap keeps its first
problems.

Two kinds of exception pass through untouched, because LangGraph needs them to pause and resume a run: its
``GraphBubbleUp`` family, which ``interrupt()`` raises, and the error it raises when an answer to a typed pause does
not fit (``langgraph.errors.is_invalid_resume``; spike S4, item 4, ``changes/2026-11-25-workbench/spikes/
S4-interrupts-resume.md``). So does what is not an ``Exception``, such as a cancellation. This is CatMaster's
interrupt-safe error handling (``catmaster/specialists/runtime.py:3942-3979`` @06b8568, re-implemented), placed in
the path itself so that every runner of the tool gets it. When a paused run resumes, LangGraph runs the tool's body
again from its start (S4): that is not a retry by this path, so a tool whose catch-up is not ``run_again`` must have
no effect before its ``interrupt()`` (plan, owner's decision 21).

On the asynchronous path a synchronous tool, every availability check, the arguments' checking, and the checking,
cutting and keeping of a result or an error run in a worker thread, never on the event loop, which the server's
stream shares (S4, items 1 and 5); the context, and so LangGraph's ``interrupt()``, goes with the tool. On the
synchronous path an asynchronous tool runs on a loop of its own, as in a tool node's worker thread, and is refused
only where an event loop is already running on the calling thread.

The text of an unexpected exception is never passed on, to the model or to the log, since it may hold a secret,
such as a key in a URL (REVIEW.md, security pass): the envelope and the log name the exception's type only. That
holds for an input model's validator too, which pydantic lets raise anything but ``ValueError`` and
``AssertionError`` as it is.
"""

from __future__ import annotations

import asyncio
import dataclasses
import difflib
import inspect
import json
import logging
from collections.abc import Awaitable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from langgraph.errors import GraphBubbleUp, is_invalid_resume
from pydantic import BaseModel

from goldilocks_workbench.budgets import load_budgets
from goldilocks_workbench.contracts.errors import ErrorEnvelope, Problem, ToolFailure
from goldilocks_workbench.dispatch.arguments import NAME_CUTOFF, ArgumentsRefused, check_arguments, refusal
from goldilocks_workbench.dispatch.caps import cap_error, cap_result, dumps
from goldilocks_workbench.dispatch.store import REFERENCE, ResultStore

if TYPE_CHECKING:  # the registry imports dispatch.arguments, so these are for annotations only
    from goldilocks_workbench.registry.registry import Registry
    from goldilocks_workbench.registry.spec import ToolContext, ToolSpec

LOG: Final = logging.getLogger(__name__)
GIVE_UP: Final = "Tell the user what happened; do not call this tool again with the same arguments."


@dataclass(frozen=True, slots=True)
class Outcome:
    """What a call gave: its typed result, or the envelope of its error, and the JSON the model gets. If the result
    was cut to fit the cap, ``truncated`` says so and ``full_result`` is the reference the store kept it under."""

    tool: ToolSpec
    content: str
    result: BaseModel | None = None
    error: ErrorEnvelope | None = None
    truncated: bool = False
    full_result: str | None = None

    def __post_init__(self) -> None:
        if (self.result is None) == (self.error is None):
            raise ValueError("an outcome holds a result or an error, not both or neither")

    @property
    def message(self) -> dict[str, Any]:
        """``{"result": ...}``, with ``"truncated"`` when the cap cut it, or ``{"error": ...}``: the message the model
        gets."""
        message: dict[str, Any] = json.loads(self.content)
        return message


def dispatch(tool: ToolSpec, arguments: object, context: ToolContext, *, store: ResultStore) -> Outcome:
    """Check the call and run the tool once, on this thread; ``store`` keeps a result the cap cuts."""
    stopped = _unavailable(tool)
    if stopped:
        return stopped
    started = _checked(tool, arguments)
    if isinstance(started, Outcome):
        return started
    try:
        answer = tool.run(started, context)
        if inspect.isawaitable(answer):
            if _loop_running():
                _close(answer)
                return _failed(tool, "tool_error", "The tool runs asynchronously and was called from a running loop.")
            answer = asyncio.run(_awaited(answer))
    except Exception as error:
        return _caught(tool, error)
    return _finish(tool, answer, store)


async def adispatch(tool: ToolSpec, arguments: object, context: ToolContext, *, store: ResultStore) -> Outcome:
    """Check the call and run the tool once, a synchronous tool in a worker thread; ``store`` as for ``dispatch``."""
    stopped = await asyncio.to_thread(_unavailable, tool)
    if stopped:
        return stopped
    started = await asyncio.to_thread(_checked, tool, arguments)
    if isinstance(started, Outcome):
        return started
    try:
        if inspect.iscoroutinefunction(tool.run):
            answer = await tool.run(started, context)
        else:
            answer = await asyncio.to_thread(tool.run, started, context)
            if inspect.isawaitable(answer):
                answer = await answer
    except Exception as error:
        return await asyncio.to_thread(_caught, tool, error)
    return await asyncio.to_thread(_finish, tool, answer, store)


def unknown_tool(model_name: str, known: Iterable[str]) -> ErrorEnvelope:
    """The envelope for a call to a tool that is not offered here, never aliased (D10), with the closest name in any
    case if it is as close as an argument's must be (``NAME_CUTOFF``): a looser match points to another calculation,
    ``dft_bands`` to ``dft_scf``."""
    names = {name.casefold(): name for name in known}
    close = difflib.get_close_matches(model_name.casefold(), list(names), n=1, cutoff=NAME_CUTOFF)
    hint = f"; did you mean {names[close[0]]}?" if close else ""
    return ErrorEnvelope(
        kind="unknown_tool",
        retriable=True,
        problems=(Problem(field="", problem=f"no tool is called {model_name!r} here{hint}"),),
        next_steps="Call one of the tools offered in this conversation.",
    )


def failure(kind: str, message: str) -> ErrorEnvelope:
    """An envelope for a failure that calling again cannot mend."""
    return ErrorEnvelope(kind=kind, retriable=False, message=message, next_steps=GIVE_UP)


def envelope_content(envelope: ErrorEnvelope, cap: int | None = None) -> str:
    """The JSON the model gets for an error, within ``cap`` tokens (default: budgets.toml's output cap)."""
    return cap_error(envelope.to_message(), load_budgets().tool_results.output_cap if cap is None else cap)


def result_content(data: Any) -> str:
    """The JSON of a whole result: compact, non-ASCII as it is, refusing numbers that are not finite."""
    return dumps({"result": data})


class Dispatcher:
    """The calls one form can make: its registry's tools (``Registry.for_form``), by the names the model calls them,
    and the store that keeps the results their caps cut. A call whose context names a form is told the limits that
    form sets on the tool's module (``ToolModule.limits``), as ``langchain_tools`` tells its tools: the caller names
    the form, never the limits."""

    def __init__(self, registry: Registry, store: ResultStore) -> None:
        self.registry = registry
        self.store = store
        self._by_name: Mapping[str, ToolSpec] = {tool.model_name: tool for tool in registry.tools}

    def find(self, model_name: str) -> ToolSpec | ErrorEnvelope:
        return self._by_name.get(model_name) or unknown_tool(model_name, self._by_name)

    def call(self, model_name: str, arguments: object, context: ToolContext) -> Outcome | ErrorEnvelope:
        tool = self.find(model_name)
        if isinstance(tool, ErrorEnvelope):
            return tool
        return dispatch(tool, arguments, self._told(tool, context), store=self.store)

    async def acall(self, model_name: str, arguments: object, context: ToolContext) -> Outcome | ErrorEnvelope:
        tool = self.find(model_name)
        if isinstance(tool, ErrorEnvelope):
            return tool
        return await adispatch(tool, arguments, self._told(tool, context), store=self.store)

    def _told(self, tool: ToolSpec, context: ToolContext) -> ToolContext:
        if context.form is None:
            return context
        limits = self.registry.module_of(tool.id).limits.get(context.form, MappingProxyType({}))
        return dataclasses.replace(context, limits=limits)


def _unavailable(tool: ToolSpec) -> Outcome | None:
    """The outcome of a call to a tool that cannot run here, or None."""
    try:
        availability = tool.availability()
    except Exception as error:
        LOG.warning("availability check of %s raised %s", tool.id, type(error).__name__)
        return _failed(tool, "unavailable", "The tool's availability could not be checked.")
    if availability.available:
        return None
    envelope = ErrorEnvelope(
        kind="unavailable",
        retriable=False,
        message=availability.reason,
        next_steps="Tell the user what the tool needs; call it again only once that has changed.",
    )
    return Outcome(tool, envelope_content(envelope), error=envelope)


def _checked(tool: ToolSpec, arguments: object) -> BaseModel | Outcome:
    try:
        return check_arguments(tool.input_model, arguments)
    except ArgumentsRefused as refused:
        envelope = refusal(tool.model_name, refused.problems)
        return Outcome(tool, envelope_content(envelope), error=envelope)
    except Exception as error:
        _pass_through(error)
        LOG.warning("checking the arguments of %s raised %s", tool.id, type(error).__name__)
        return _failed(tool, "tool_error", f"Checking the arguments failed with {type(error).__name__}.")


def _pass_through(error: Exception) -> None:
    """Raise LangGraph's interrupt and an invalid answer to a typed pause again; return for anything else."""
    if isinstance(error, GraphBubbleUp) or is_invalid_resume(error):
        raise error


def _caught(tool: ToolSpec, error: Exception) -> Outcome:
    _pass_through(error)
    if isinstance(error, ToolFailure):
        return Outcome(tool, envelope_content(error.envelope, tool.output_cap), error=error.envelope)
    LOG.warning("tool %s raised %s", tool.id, type(error).__name__)
    return _failed(tool, "tool_error", f"The tool failed with {type(error).__name__}.")


def _finish(tool: ToolSpec, answer: object, store: ResultStore) -> Outcome:
    if isinstance(answer, ErrorEnvelope):
        return Outcome(tool, envelope_content(answer, tool.output_cap), error=answer)
    if answer is None:
        return _failed(tool, "no_result", "The tool returned nothing.")
    try:
        # Dumped without pydantic's warnings, since the result is validated again on the next line, and without
        # computed fields, which validation would refuse as extra; they come back in the last dump.
        data = (
            answer.model_dump(warnings=False, exclude_computed_fields=True) if isinstance(answer, BaseModel) else answer
        )
        result = tool.return_model.model_validate(data, by_alias=True, by_name=True)
        dumped = result.model_dump(mode="json", by_alias=True)
        content = result_content(dumped)
    except Exception as error:
        _pass_through(error)
        LOG.warning("tool %s returned a result that does not fit its return model (%s)", tool.id, type(error).__name__)
        return _failed(tool, "invalid_result", "The tool returned a result that does not match its return schema.")
    try:
        capped = cap_result(
            dumped,
            content,
            schema=tool.return_schema,
            cap=tool.output_cap,
            run_again=tool.runs_again_safely,
            keep=lambda: _kept(tool, content, store),
        )
    except Exception as error:
        LOG.warning("the output cap of %s failed (%s)", tool.id, type(error).__name__)
        return _failed(tool, "result_too_large", "The tool's result is over its output cap and could not be cut.")
    return Outcome(tool, capped.content, result=result, truncated=capped.truncated, full_result=capped.full_result)


def _kept(tool: ToolSpec, content: str, store: ResultStore) -> str | None:
    """The reference the store keeps the full result under, or None if it failed."""
    try:
        reference = store.put(tool.id, content)
    except Exception as error:
        LOG.warning("the result store did not keep %s's result (%s)", tool.id, type(error).__name__)
        return None
    if not isinstance(reference, str) or not REFERENCE.fullmatch(reference):
        LOG.warning("the result store gave %s's result a reference that is not usable", tool.id)
        return None
    return reference


def _failed(tool: ToolSpec, kind: str, message: str) -> Outcome:
    envelope = failure(kind, message)
    return Outcome(tool, envelope_content(envelope), error=envelope)


def _loop_running() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def _awaited(answer: Awaitable[object]) -> object:
    return await answer


def _close(answer: Awaitable[object]) -> None:
    close = getattr(answer, "close", None)
    if callable(close):
        close()
