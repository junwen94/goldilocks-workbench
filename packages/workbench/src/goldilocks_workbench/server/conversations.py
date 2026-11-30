"""Turns, answers and resumes of a form's agent, as frames (plan, M2; D3; D33.4; the design S4's server tested,
``spikes/S4/s4_app.py``).

- **A turn** sends the user's text to the thread's run and streams its frames. If the thread has pending pauses, the
  text answers each of them with its kind's rejection carrying the text, and becomes no new message
  (``server.pauses``).
- **An answer** names one pending pause. It is refused before anything runs if the pause is not pending, or if the
  answer does not fit the pause's kind (strictly); otherwise the run resumes with it.
- **One thing at a time per thread**: turns, answers and resumes of one thread hold its lock, so that two answers
  for one pause cannot both pass (S4, "What this means for M2").
- **The end of a run**: a card frame with every pending pause and ``end`` "paused"; or ``end`` "finished". A model
  outage (``models.outage.ModelOutage``) gives the outage frame and ``end`` "waiting_for_model": the thread waits, the
  server asks the model's role whether it answers every ``probe_every`` seconds, and when it does the run resumes from
  its checkpoint by itself, its frames going to the owner's events (``server.notify``). Any other error gives its
  kind only, never its message, which may quote the request.

Text frames come from the model calls of the ``reply_nodes`` only (create_agent's model node is ``model``), so a model
called inside a tool, such as the router's forced choice, never shows in the chat. Tool status frames name the tool,
never its arguments or result.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable, Iterable
from datetime import UTC, datetime
from typing import Any, Final

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.errors import is_invalid_resume
from langgraph.types import Command

from goldilocks_workbench.models.outage import ModelHealth, ModelOutage
from goldilocks_workbench.server.frames import (
    CardFrame,
    EndFrame,
    ErrorFrame,
    OutageFrame,
    RefusedFrame,
    TextFrame,
    ToolStatusFrame,
)
from goldilocks_workbench.server.notify import Notifier, RunStateEvent, ThreadFrameEvent
from goldilocks_workbench.server.pauses import AnswerRefused, PauseKinds, UntypedPause, cards, check_answer, rejection

LOG: Final = logging.getLogger(__name__)
Frame = TextFrame | ToolStatusFrame | CardFrame | RefusedFrame | OutageFrame | ErrorFrame | EndFrame


class Conversations:
    """Runs a compiled agent graph for the server, one thread at a time per thread."""

    def __init__(
        self,
        graph: Any,
        *,
        kinds: PauseKinds,
        notifier: Notifier,
        health: ModelHealth,
        probe: Callable[[str], bool],
        reply_nodes: Iterable[str] = ("model",),
        probe_every: float = 5.0,
    ) -> None:
        self.graph = graph
        self.kinds = kinds
        self.notifier = notifier
        self.health = health
        self.probe = probe
        self.reply_nodes = frozenset(reply_nodes)
        self.probe_every = probe_every
        self._locks: dict[str, asyncio.Lock] = {}
        self._waiting: dict[str, str] = {}
        """Thread ID -> owner, for runs that wait for a model."""
        self._waiter: asyncio.Task[None] | None = None

    def waiting(self) -> tuple[str, ...]:
        return tuple(sorted(self._waiting))

    def lock(self, thread_id: str) -> asyncio.Lock:
        return self._locks.setdefault(thread_id, asyncio.Lock())

    async def turn(self, owner: str, thread_id: str, text: str) -> AsyncIterator[Frame]:
        async with self.lock(thread_id):
            state = await self.graph.aget_state(_config(thread_id))
            given: Any
            if state.interrupts:
                try:
                    pending = cards(state.interrupts, self.kinds)
                    given = Command(resume={card.pause_id: rejection(card, text, self.kinds) for card in pending})
                except (UntypedPause, AnswerRefused) as error:
                    for frame in _refused(thread_id, "untyped_pause", state.interrupts, error):
                        yield frame
                    return
            else:
                given = {"messages": [HumanMessage(text)]}
            async for frame in self._run(owner, thread_id, given):
                yield frame

    async def answer(self, owner: str, thread_id: str, pause_id: str, answer: Any) -> AsyncIterator[Frame]:
        async with self.lock(thread_id):
            state = await self.graph.aget_state(_config(thread_id))
            pending = {item.id: item for item in state.interrupts}
            if pause_id not in pending:
                for frame in _refused(thread_id, "not_pending", state.interrupts):
                    yield frame
                return
            try:
                card = cards([pending[pause_id]], self.kinds)[0]
            except UntypedPause as error:
                for frame in _refused(thread_id, "untyped_pause", state.interrupts, error):
                    yield frame
                return
            try:
                checked = check_answer(card, answer, self.kinds)
            except AnswerRefused as error:
                for frame in _refused(thread_id, "invalid_answer", state.interrupts, error):
                    yield frame
                return
            async for frame in self._run(owner, thread_id, Command(resume={pause_id: checked})):
                yield frame

    async def pending_cards(self, thread_id: str) -> CardFrame | None:
        """The card of the thread's pending pauses, if any, as a reloaded page shows it."""
        state = await self.graph.aget_state(_config(thread_id))
        if not state.interrupts:
            return None
        return CardFrame(thread_id=thread_id, pauses=cards(state.interrupts, self.kinds))

    async def close(self) -> None:
        if self._waiter is not None:
            self._waiter.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._waiter

    # A run, as frames.

    async def _run(self, owner: str, thread_id: str, given: Any) -> AsyncIterator[Frame]:
        config = _config(thread_id)
        try:
            async for mode, chunk in self.graph.astream(given, config, stream_mode=["messages", "updates"]):
                for frame in self._frames(thread_id, mode, chunk):
                    yield frame
        except ModelOutage as outage:
            self._waiting[thread_id] = owner
            change = self.health.down().get(outage.role)
            yield OutageFrame(
                thread_id=thread_id,
                role=outage.role,
                model=outage.model,
                state="down",
                since=change.since if change else _now(),
                reason=outage.reason,
            )
            yield EndFrame(thread_id=thread_id, status="waiting_for_model")
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="waiting_for_model"), owner)
            self._wait_for_models()
            return
        except Exception as error:
            if is_invalid_resume(error):
                state = await self.graph.aget_state(config)
                for frame in _refused(thread_id, "invalid_answer", state.interrupts, error):
                    yield frame
                return
            LOG.warning("a run of thread %s failed with %s", thread_id, type(error).__name__)
            yield ErrorFrame(thread_id=thread_id, kind=type(error).__name__)
            yield EndFrame(thread_id=thread_id, status="failed")
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="failed"), owner)
            return
        self._waiting.pop(thread_id, None)
        state = await self.graph.aget_state(config)
        if state.interrupts:
            try:
                pending = cards(state.interrupts, self.kinds)
            except UntypedPause as error:
                for frame in _refused(thread_id, "untyped_pause", state.interrupts, error):
                    yield frame
                return
            yield CardFrame(thread_id=thread_id, pauses=pending)
            yield EndFrame(thread_id=thread_id, status="paused")
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="paused"), owner)
        else:
            yield EndFrame(thread_id=thread_id, status="finished")
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="finished"), owner)

    def _frames(self, thread_id: str, mode: str, chunk: Any) -> Iterable[Frame]:
        if mode == "messages":
            message, metadata = chunk
            node = metadata.get("langgraph_node") if isinstance(metadata, dict) else None
            if isinstance(message, AIMessageChunk | AIMessage) and node in self.reply_nodes and message.text:
                yield TextFrame(thread_id=thread_id, text=str(message.text))
            return
        if mode != "updates" or not isinstance(chunk, dict):
            return
        for update in chunk.values():
            messages = update.get("messages") if isinstance(update, dict) else None
            for message in messages if isinstance(messages, list) else []:
                if isinstance(message, AIMessage):
                    for call in message.tool_calls:
                        yield ToolStatusFrame(
                            thread_id=thread_id, call_id=str(call.get("id") or ""), tool=call["name"], state="started"
                        )
                elif isinstance(message, ToolMessage):
                    yield ToolStatusFrame(
                        thread_id=thread_id,
                        call_id=message.tool_call_id,
                        tool=str(message.name or ""),
                        state="failed" if message.status == "error" else "succeeded",
                    )

    # Waiting for a model, and resuming.

    def _wait_for_models(self) -> None:
        if self._waiter is None or self._waiter.done():
            self._waiter = asyncio.get_running_loop().create_task(self._resume_when_back())

    async def _resume_when_back(self) -> None:
        while self._waiting:
            down = self.health.down()
            for role, change in down.items():
                if await asyncio.to_thread(self.probe, role):
                    self.health.mark_up(role, change.model)
            if self.health.down():
                await asyncio.sleep(self.probe_every)
                continue
            for thread_id, owner in sorted(self._waiting.items()):
                async with self.lock(thread_id):
                    if self._waiting.get(thread_id) != owner:
                        continue
                    self._waiting.pop(thread_id)
                    async for frame in self._run(owner, thread_id, None):
                        self.notifier.publish(ThreadFrameEvent(thread_id=thread_id, frame=frame), owner)
            if self._waiting:
                await asyncio.sleep(self.probe_every)


def _config(thread_id: str) -> Any:
    return {"configurable": {"thread_id": thread_id}}


def _refused(thread_id: str, reason: Any, pending: Iterable[Any], error: BaseException | None = None) -> list[Frame]:
    problems: tuple[str, ...] = ()
    if isinstance(error, AnswerRefused):
        problems = error.problems
    elif error is not None:
        problems = (str(error),) if isinstance(error, UntypedPause) else ("the answer does not fit the pause",)
    return [
        RefusedFrame(thread_id=thread_id, reason=reason, problems=problems, pending=tuple(item.id for item in pending)),
        EndFrame(thread_id=thread_id, status="refused"),
    ]


def _now() -> datetime:
    return datetime.now(UTC)
