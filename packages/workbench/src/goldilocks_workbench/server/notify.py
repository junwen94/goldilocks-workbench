"""The one notifier: typed events to every listener (plan, M2: "notifier and one status"; hook 18: "one notifier and one
status: typed events").

Everything that happens outside a request reaches the page through it: a model going down or coming back (D33.4), a
run's frames when it resumes by itself after an outage, and a run's change of state. ``RunStateEvent`` and
``ModelHealthEvent`` name a thread by its ID and a run's state only, never a task's or a material's name, and the macOS
app's system notifications (owner's decision 10, M17) and the Dock badge are built from them alone: a notification
shows a name only if the user turns on the D51 preference that adds the task's name (M12). ``ThreadFrameEvent`` carries
a run's frames, the model's text and cards included, for the page only, never for a notification.

An event is for one owner, or for everyone (a model's health). A listener gets the events for its owner and everyone's.
``publish`` may be called from any thread; each listener's queue is fed on its own loop. A listener that falls more
than ``QUEUE_SIZE`` events behind loses the oldest, and the count of events it lost is kept.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from goldilocks_workbench.server.frames import Frame

QUEUE_SIZE: Final = 1000
_EVENT = ConfigDict(extra="forbid", frozen=True)


class ModelHealthEvent(BaseModel):
    model_config = _EVENT
    type: Literal["model_health"] = "model_health"
    role: str
    model: str
    health: Literal["up", "down"]
    since: datetime
    reason: str | None = None


class ThreadFrameEvent(BaseModel):
    """A frame of a thread's run that came outside any request, as when the run resumed after an outage."""

    model_config = _EVENT
    type: Literal["thread_frame"] = "thread_frame"
    thread_id: str
    frame: Frame


class RunStateEvent(BaseModel):
    """A thread's run paused for the user, finished, failed or waits for a model: the moments a system notification
    is raised (owner's decision 10). No task or material name."""

    model_config = _EVENT
    type: Literal["run_state"] = "run_state"
    thread_id: str
    state: Literal["paused", "finished", "failed", "waiting_for_model"]


class ClosingEvent(BaseModel):
    """The server is stopping: a listener's stream ends."""

    model_config = _EVENT
    type: Literal["closing"] = "closing"


Event = Annotated[ModelHealthEvent | ThreadFrameEvent | RunStateEvent | ClosingEvent, Field(discriminator="type")]


@dataclass
class _Listener:
    owner: str | None
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[BaseModel] = field(default_factory=lambda: asyncio.Queue(QUEUE_SIZE))
    lost: int = 0

    def offer(self, event: BaseModel) -> None:
        """On the listener's loop: queue the event, dropping the oldest if full."""
        if self.queue.full():
            self.queue.get_nowait()
            self.lost += 1
        self.queue.put_nowait(event)


class Notifier:
    """Typed events to listeners, by owner; safe to publish from any thread."""

    def __init__(self) -> None:
        self._listeners: list[_Listener] = []
        self._lock = threading.Lock()

    def publish(self, event: BaseModel, owner: str | None = None) -> None:
        """Send the event to its owner's listeners, or to everyone's if ``owner`` is None."""
        with self._lock:
            listeners = [item for item in self._listeners if owner is None or item.owner == owner]
        for listener in listeners:
            try:
                listener.loop.call_soon_threadsafe(listener.offer, event)
            except RuntimeError:  # the listener's loop has closed
                self._drop(listener)

    @asynccontextmanager
    async def listen(self, owner: str | None) -> AsyncIterator[asyncio.Queue[BaseModel]]:
        """A queue of the events for this owner and for everyone, while the context is open."""
        listener = _Listener(owner, asyncio.get_running_loop())
        with self._lock:
            self._listeners.append(listener)
        try:
            yield listener.queue
        finally:
            self._drop(listener)

    def close(self) -> None:
        """Tell every listener the server is stopping, so that its stream ends."""
        self.publish(ClosingEvent())

    def listeners(self) -> int:
        with self._lock:
            return len(self._listeners)

    def _drop(self, listener: _Listener) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)
