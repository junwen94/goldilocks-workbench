"""Registry tools as LangChain tools (D10), so that every call from a tool node, create_agent (ada plan, A1) or Deep
Agents (M7) takes the dispatch path, and the guard around a tool node.

D10: "Tools are Python: LangChain tools with Pydantic arguments." The Pydantic input model defines and checks the
arguments; LangChain is given its JSON schema as a dict (plan, owner's decision 19). With the model class, LangChain
would validate first, in lax mode ("60" becoming 60), and a slip would reach the model in LangChain's words instead
of the refusal; with the dict, LangChain passes the arguments through unchecked, and ``check_arguments`` is the one
check (langchain-core 1.8.5, ``tools/base.py:817-819``).

The tool learns its call's ID from ``run``/``arun``, whose ``tool_call_id`` keyword ``invoke``/``ainvoke`` fill from
the ToolCall (``tools/base.py:1023, 1151, 1353-1388``), and keeps it in a context variable that LangChain copies into
``_run``/``_arun``. ``_run`` takes the arguments only, so LangChain injects nothing into them, and an argument the
model names ``tool_call_id``, ``config``, ``run_manager`` or ``callbacks`` is refused as unknown; ``self`` is
positional-only, so an argument named ``self`` is refused as unknown too, instead of raising a ``TypeError``. The
answer is a ToolMessage the dispatch path builds itself, with the call's ID, the tool's name and ``status="error"``
for every envelope. The answer fits the tool's output cap; a result the cap cut is kept in the store the tools were
made with (``validation.caps``, ``dispatch.store``).

The guard (``guard_tool_call``, ``aguard_tool_call``) wraps a tool node's calls: it answers a call to a tool the node
does not have with the envelope and the closest name, instead of the node's own text, and turns an exception from a
tool that is not a registry tool into the envelope, letting LangGraph's interrupt and an invalid answer to a typed
pause through (plan, M1: "error middleware that re-raises LangGraph's interrupt"; CatMaster's interrupt-safe error
middleware, ``catmaster/specialists/runtime.py:3942-3979`` @06b8568, re-implemented). A tool node needs both, since
a synchronous graph uses only the synchronous one (langgraph-prebuilt 1.1.3).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextvars import ContextVar
from types import MappingProxyType
from typing import Any, Final

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphBubbleUp, is_invalid_resume
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from pydantic import SkipValidation

from goldilocks_workbench.contracts.errors import ErrorEnvelope, failure
from goldilocks_workbench.dispatch.call import Outcome, adispatch, dispatch, unknown_tool
from goldilocks_workbench.dispatch.store import ResultStore
from goldilocks_workbench.registry.registry import Registry
from goldilocks_workbench.registry.spec import Form, ToolContext, ToolSpec, frozen_json
from goldilocks_workbench.validation.caps import envelope_content

LOG: Final = logging.getLogger(__name__)
_CALL_ID: Final[ContextVar[str | None]] = ContextVar("goldilocks_tool_call_id", default=None)

Answer = ToolMessage | Command[Any]
Execute = Callable[[ToolCallRequest], Answer]
AsyncExecute = Callable[[ToolCallRequest], Awaitable[Answer]]


class RegistryTool(BaseTool):
    """A registry entry as a LangChain tool whose every call takes the dispatch path."""

    spec: ToolSpec
    store: ResultStore
    form: Form | None = None
    limits: SkipValidation[Mapping[str, Any]] = MappingProxyType({})
    """Kept as given, read-only all the way down: pydantic would turn it into a dict that a call could change."""

    def __init__(
        self, spec: ToolSpec, store: ResultStore, *, form: Form | None = None, limits: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(
            name=spec.model_name,
            description=spec.summary,
            args_schema=spec.input_schema,
            spec=spec,
            store=store,
            form=form,
            limits=frozen_json(dict(limits or {})),
        )

    def run(self, *args: Any, **kwargs: Any) -> Any:
        token = _CALL_ID.set(kwargs.get("tool_call_id"))
        try:
            return super().run(*args, **kwargs)
        finally:
            _CALL_ID.reset(token)

    async def arun(self, *args: Any, **kwargs: Any) -> Any:
        token = _CALL_ID.set(kwargs.get("tool_call_id"))
        try:
            return await super().arun(*args, **kwargs)
        finally:
            _CALL_ID.reset(token)

    def _run(self, /, **arguments: Any) -> ToolMessage | str:
        call_id = _CALL_ID.get()
        return self._answer(dispatch(self.spec, arguments, self._context(call_id), store=self.store), call_id)

    async def _arun(self, /, **arguments: Any) -> ToolMessage | str:
        call_id = _CALL_ID.get()
        return self._answer(await adispatch(self.spec, arguments, self._context(call_id), store=self.store), call_id)

    def _context(self, call_id: str | None) -> ToolContext:
        return ToolContext(tool_call_id=call_id or "", form=self.form, limits=self.limits)

    def _answer(self, outcome: Outcome, call_id: str | None) -> ToolMessage | str:
        if call_id is None:
            return outcome.content
        status = "error" if outcome.error is not None else "success"
        return ToolMessage(content=outcome.content, tool_call_id=call_id, name=self.name, status=status)


def langchain_tools(registry: Registry, store: ResultStore, *, form: Form | None = None) -> list[RegistryTool]:
    """The registry's tools as LangChain tools, to bind to a model and run in a tool node; ``store`` keeps the results
    their caps cut. With a form, only the tools it offers, each told the form and the limits it sets on the tool's
    module."""
    if form is None:
        return [RegistryTool(tool, store) for tool in registry.tools]
    offered = registry.for_form(form)
    return [
        RegistryTool(tool, store, form=form, limits=offered.module_of(tool.id).limits.get(form, {}))
        for tool in offered.tools
    ]


def guards(
    known: Iterable[str],
) -> tuple[Callable[[ToolCallRequest, Execute], Answer], Callable[[ToolCallRequest, AsyncExecute], Awaitable[Answer]]]:
    """The synchronous and asynchronous guards for a tool node that offers these tool names."""
    names = tuple(known)

    def guard_tool_call(request: ToolCallRequest, execute: Execute) -> Answer:
        if request.tool is None:
            return _message(unknown_tool(str(request.tool_call["name"]), names), request)
        try:
            return execute(request)
        except Exception as error:
            return _guarded(error, request)

    async def aguard_tool_call(request: ToolCallRequest, execute: AsyncExecute) -> Answer:
        if request.tool is None:
            return _message(unknown_tool(str(request.tool_call["name"]), names), request)
        try:
            return await execute(request)
        except Exception as error:
            return _guarded(error, request)

    return guard_tool_call, aguard_tool_call


def tool_node(registry: Registry, store: ResultStore, *, form: Form | None = None) -> ToolNode:
    """A tool node running the registry's tools behind the guards. It runs all calls of one message in one task, so
    on resume a sibling call that had finished runs again; create_agent and Deep Agents send each call as its own
    task (research for this PR, langgraph-prebuilt 1.1.3), and a runner with side-effecting tools must too (plan,
    owner's decision 21)."""
    tools = langchain_tools(registry, store, form=form)
    sync_guard, async_guard = guards(tool.name for tool in tools)
    return ToolNode(tools, wrap_tool_call=sync_guard, awrap_tool_call=async_guard)


def _guarded(error: Exception, request: ToolCallRequest) -> ToolMessage:
    if isinstance(error, GraphBubbleUp) or is_invalid_resume(error):
        raise error
    LOG.warning("tool call %s raised %s", request.tool_call.get("name"), type(error).__name__)
    return _message(failure("tool_error", f"The tool failed with {type(error).__name__}."), request)


def _message(envelope: ErrorEnvelope, request: ToolCallRequest) -> ToolMessage:
    call = request.tool_call
    return ToolMessage(
        content=envelope_content(envelope), tool_call_id=str(call["id"]), name=str(call["name"]), status="error"
    )
