"""Turns, answers and resumes of a form's agent, as frames (plan, M2; D3; D33.4; the design S4's server tested,
``spikes/S4/s4_app.py``).

- **A turn** sends the user's text to the thread's run and streams its frames. If the thread has pending pauses, the
  text answers each of them with its kind's rejection carrying the text, and becomes no new message
  (``pauses.protocol``); if one of them cannot be rejected, the text is refused and nothing runs.
- **An answer** names one pending pause. It is refused before anything runs if the pause is not pending, or if the
  answer does not fit the pause's kind and payload (strictly); otherwise the run resumes with it.
- **One thing at a time per thread**: turns, answers and resumes of one thread hold its lock, so that two answers
  for one pause cannot both pass (S4, "What this means for M2"). A lock no one holds or waits for is let go.
- **The end of a run**: a card frame with every pending pause and ``end`` "paused"; or ``end`` "finished". A model
  outage (``models.outage.ModelOutage``) gives the outage frame and ``end`` "waiting_for_model": the thread waits for
  that role's model, the server probes the roles its waiting threads need every ``probe_every`` seconds, at once, and
  when a thread's role answers its run resumes from its checkpoint by itself, its frames going to the owner's events
  (``server.notify``). The probe does not mark a model up; the resumed run's model call does, if it succeeds. If it
  fails again, as when Ollama answers but cannot load the model, nothing is said again and the next resume waits twice
  as long, up to ``MAX_WAIT_S``. Any other error gives its kind only, never its message, which may quote the request.
- **Bookkeeping before frames**: a run's state is recorded, and its events published, before its last frames are
  yielded, since a client that goes away closes the stream at a yield and nothing after it would run.
- **Waiting lives in memory.** After a restart, a thread that waited for a model is found by the start-up catch-up of
  turns cut off part-way (D33.1, M8), not here.

Text frames come from the model calls of the ``reply_nodes`` only (create_agent's model node is ``model``), so a model
called inside a tool, such as the router's forced choice, never shows in the chat. Tool status frames name the tool,
never its arguments or result.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import weakref
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.errors import is_invalid_resume
from langgraph.types import Command

from goldilocks_workbench.models.outage import ModelHealth, ModelOutage
from goldilocks_workbench.pauses.protocol import AnswerRefused, PauseKinds, UntypedPause, cards, check_answer, rejection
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

LOG: Final = logging.getLogger(__name__)
Frame = TextFrame | ToolStatusFrame | CardFrame | RefusedFrame | OutageFrame | ErrorFrame | EndFrame


MAX_WAIT_S: Final = 300.0
"""The longest wait between two resumes of a run whose model answered the probe but failed again (Claude's choice)."""


@dataclass(frozen=True)
class Waiting:
    owner: str
    role: str
    tries: int = 0
    """Resumes that met the outage again."""
    next_try: float = 0.0
    """The loop's time before which the run is not resumed again."""


class Conversations:
    """Runs a compiled agent graph for the server, one thing at a time per thread."""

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
        for method in ("astream", "aget_state"):
            if not callable(getattr(graph, method, None)):
                raise TypeError(f"the form's graph has no {method}(): build_graph must return a compiled graph")
        self.graph = graph
        self.kinds = kinds
        self.notifier = notifier
        self.health = health
        self.probe = probe
        self.reply_nodes = frozenset(reply_nodes)
        self.probe_every = probe_every
        # A thread's lock lives while a turn, an answer, a resume or a delete holds it or waits for it, and goes when
        # none does, so that the process keeps no lock for every thread it ever touched (chat's anonymous threads, M18).
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._waiting: dict[str, Waiting] = {}
        self._waiter: asyncio.Task[None] | None = None

    def waiting(self, owner: str | None = None) -> tuple[str, ...]:
        """The threads that wait for a model, of one owner or of all."""
        return tuple(sorted(t for t, w in self._waiting.items() if owner is None or w.owner == owner))

    def forget(self, thread_id: str) -> None:
        """Stop waiting for a thread, as when it is deleted."""
        self._waiting.pop(thread_id, None)

    def lock(self, thread_id: str) -> asyncio.Lock:
        lock = self._locks.get(thread_id)
        if lock is None:
            lock = self._locks[thread_id] = asyncio.Lock()
        return lock

    async def turn(self, owner: str, thread_id: str, text: str) -> AsyncIterator[Frame]:
        async with self.lock(thread_id):
            state = await self.graph.aget_state(_config(thread_id))
            given: Any
            if state.interrupts:
                try:
                    pending = cards(state.interrupts, self.kinds)
                    given = Command(resume={card.pause_id: rejection(card, text, self.kinds) for card in pending})
                except UntypedPause as error:
                    for frame in _refused(thread_id, "untyped_pause", state.interrupts, error):
                        yield frame
                    return
                except AnswerRefused as error:
                    reason = "invalid_answer" if error.rejectable else "cannot_reject"
                    for frame in _refused(thread_id, reason, state.interrupts, error):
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

    async def _run(
        self, owner: str, thread_id: str, given: Any, resumed: Waiting | None = None
    ) -> AsyncIterator[Frame]:
        config = _config(thread_id)
        last: list[Frame]
        try:
            async for mode, chunk in self.graph.astream(given, config, stream_mode=["messages", "updates"]):
                for frame in self._frames(thread_id, mode, chunk):
                    yield frame
            state = await self.graph.aget_state(config)
        except ModelOutage as outage:
            if resumed is not None and resumed.role == outage.role:
                # The probe answered but the model did not: nothing changed for the user, so nothing is said again,
                # and the next resume waits twice as long, up to MAX_WAIT_S.
                tries = resumed.tries + 1
                wait = min(self.probe_every * 2**tries, MAX_WAIT_S)
                self._waiting[thread_id] = Waiting(owner, outage.role, tries, asyncio.get_running_loop().time() + wait)
                return
            self._waiting[thread_id] = Waiting(owner, outage.role)
            change = self.health.down().get(outage.role)
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="waiting_for_model"), owner)
            self._wait_for_models()
            last = [
                OutageFrame(
                    thread_id=thread_id,
                    role=outage.role,
                    model=outage.model,
                    state="down",
                    since=change.since if change else datetime.now(UTC),
                    reason=outage.reason,
                ),
                EndFrame(thread_id=thread_id, status="waiting_for_model"),
            ]
        except Exception as error:
            self._waiting.pop(thread_id, None)
            if is_invalid_resume(error):
                state = await self.graph.aget_state(config)
                last = _refused(thread_id, "invalid_answer", state.interrupts, error)
            else:
                LOG.warning("a run of thread %s failed with %s", thread_id, type(error).__name__)
                self.notifier.publish(RunStateEvent(thread_id=thread_id, state="failed"), owner)
                last = [
                    ErrorFrame(thread_id=thread_id, kind=type(error).__name__),
                    EndFrame(thread_id=thread_id, status="failed"),
                ]
        else:
            self._waiting.pop(thread_id, None)
            last = self._end(owner, thread_id, state)
        for frame in last:
            yield frame

    def _end(self, owner: str, thread_id: str, state: Any) -> list[Frame]:
        """The frames that end a run that ran, with its state published first."""
        if not state.interrupts:
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="finished"), owner)
            return [EndFrame(thread_id=thread_id, status="finished")]
        try:
            pending = cards(state.interrupts, self.kinds)
        except UntypedPause:
            LOG.warning("a run of thread %s paused at a pause no kind knows", thread_id)
            self.notifier.publish(RunStateEvent(thread_id=thread_id, state="failed"), owner)
            return [
                ErrorFrame(thread_id=thread_id, kind="UntypedPause"),
                EndFrame(thread_id=thread_id, status="failed"),
            ]
        self.notifier.publish(RunStateEvent(thread_id=thread_id, state="paused"), owner)
        return [CardFrame(thread_id=thread_id, pauses=pending), EndFrame(thread_id=thread_id, status="paused")]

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
            self._waiter.add_done_callback(_log_failure)

    async def _resume_when_back(self) -> None:
        loop = asyncio.get_running_loop()
        while self._waiting:
            roles = sorted({waiting.role for waiting in self._waiting.values()})
            answers = dict(zip(roles, await asyncio.gather(*(self._answers(role) for role in roles)), strict=True))
            for thread_id, waiting in sorted(self._waiting.items()):
                # A thread that began waiting for another role while the probes ran is probed at the next round.
                if answers.get(waiting.role, False) and waiting.next_try <= loop.time():
                    await self._resume(thread_id, waiting)
            if self._waiting:
                await asyncio.sleep(self.probe_every)

    async def _answers(self, role: str) -> bool:
        try:
            return bool(await asyncio.to_thread(self.probe, role))
        except Exception as error:
            LOG.warning("the probe of the %s model failed with %s", role, type(error).__name__)
            return False

    async def _resume(self, thread_id: str, waiting: Waiting) -> None:
        async with self.lock(thread_id):
            if self._waiting.get(thread_id) != waiting:
                return  # deleted, or resumed by a turn of its own meanwhile
            self._waiting.pop(thread_id)
            try:
                async for frame in self._run(waiting.owner, thread_id, None, resumed=waiting):
                    self.notifier.publish(ThreadFrameEvent(thread_id=thread_id, frame=frame), waiting.owner)
            except Exception as error:
                LOG.warning("resuming thread %s failed with %s", thread_id, type(error).__name__)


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


def _log_failure(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        LOG.warning("waiting for the models stopped with %s", type(task.exception()).__name__)
