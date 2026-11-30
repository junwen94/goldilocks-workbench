"""A model that does not answer is a state of its own (plan, M2: "an outage state"; D33.4: "A model outage, for example
Ollama not answering, is a state of its own: a card tells the user, the agent retries by itself, and the run resumes
from its checkpoint when the model is back").

Which failures are an outage: the server cannot be reached, does not answer in time, or says it is unavailable or
failed (litellm's connection, timeout, 502, 503 and 500 errors). A refused key, a request the server rejects and a
context that is too long are not: trying again later would not help, so they reach the caller at once. A request that
fails as an outage is tried again a few times (``RetryPolicy``); if it still fails, the model layer marks the model
down here and raises ``ModelOutage``, and the server shows the outage card, waits until ``probe`` succeeds and resumes
the run from its checkpoint (``server``). The first answer from a model marked down marks it up again.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

from litellm.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadGatewayError,
    InternalServerError,
    ServiceUnavailableError,
)

OUTAGE_ERRORS: Final[tuple[type[BaseException], ...]] = (
    APIConnectionError,  # litellm's Timeout is a subclass
    ServiceUnavailableError,
    InternalServerError,
    BadGatewayError,
)
AUTH_ERRORS: Final[tuple[type[BaseException], ...]] = (AuthenticationError,)


def is_outage(error: BaseException) -> bool:
    return isinstance(error, OUTAGE_ERRORS)


class ModelOutage(RuntimeError):
    """A model did not answer after the retries; the run waits for it (D33.4)."""

    def __init__(self, role: str, model: str, reason: str) -> None:
        super().__init__(f"the {role} model {model} is not answering ({reason})")
        self.role = role
        self.model = model
        self.reason = reason


@dataclass(frozen=True)
class RetryPolicy:
    """How a failed attempt is tried again: the waits, in seconds, before each retry of an outage. Their count is the
    number of retries. A refused key is fetched again and tried once more, without a wait."""

    waits: tuple[float, ...] = (1.0, 4.0)

    @property
    def attempts(self) -> int:
        return len(self.waits) + 1


Health = Literal["up", "down"]


@dataclass(frozen=True)
class HealthChange:
    """A model went down or came back."""

    role: str
    model: str
    health: Health
    since: datetime
    reason: str | None = None
    """For ``down``: the last error's class name."""


@dataclass
class ModelHealth:
    """Which roles' models are down, since when and why; tells its listeners when that changes. Safe from several
    threads; a listener is called on the thread that saw the change and must not block."""

    _down: dict[str, HealthChange] = field(default_factory=dict)
    _listeners: list[Callable[[HealthChange], None]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def subscribe(self, listener: Callable[[HealthChange], None]) -> None:
        with self._lock:
            self._listeners.append(listener)

    def mark_down(self, role: str, model: str, reason: str) -> None:
        with self._lock:
            if role in self._down:
                return
            change = self._down[role] = HealthChange(role, model, "down", datetime.now(UTC), reason)
            listeners = list(self._listeners)
        for listener in listeners:
            listener(change)

    def mark_up(self, role: str, model: str) -> None:
        with self._lock:
            if self._down.pop(role, None) is None:
                return
            change = HealthChange(role, model, "up", datetime.now(UTC))
            listeners = list(self._listeners)
        for listener in listeners:
            listener(change)

    def down(self) -> dict[str, HealthChange]:
        """The roles whose model is down now, with when and why."""
        with self._lock:
            return dict(self._down)
