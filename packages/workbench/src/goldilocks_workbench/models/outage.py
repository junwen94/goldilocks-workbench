"""A model that does not answer is a state of its own (plan, M2: "an outage state"; D33.4: "A model outage, for example
Ollama not answering, is a state of its own: a card tells the user, the agent retries by itself, and the run resumes
from its checkpoint when the model is back").

Which failures are an outage: the server cannot be reached or does not answer in time, or it answers with a server
error (500, 502, 503, 504). A refused key, a model the server does not have, a request it rejects and a context that
is too long are not: trying again later would not help, so they reach the caller at once. litellm's error type alone
cannot tell them apart for Ollama, the default: its ``ollama_chat`` provider raises ``APIConnectionError`` for every
HTTP failure, 400, 401 and 404 included, and keeps the real cause, an ``httpx`` error, in the exception's chain
(litellm 1.83.0, checked against a stand-in Ollama server for this milestone). So the chain is read first: an
``httpx`` transport error or timeout is an outage, except an address whose scheme is not ``http`` or ``https``, which
is a configuration error that waiting would not fix; an HTTP status error is one if its status is a server error, and a
refused key if it is 401 or 403. Only when the chain holds neither does litellm's type decide; its ``Timeout`` is not a
subclass of its ``APIConnectionError``, so both are named.

A request that fails as an outage is tried again a few times (``RetryPolicy``); if it still fails, the model layer
marks the model down here and raises ``ModelOutage``, and the server shows the outage card, waits until the model's
probe succeeds and resumes the run from its checkpoint (``server.conversations``). The first answer from a model
marked down marks it up again.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

import httpx
from litellm.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadGatewayError,
    InternalServerError,
    ServiceUnavailableError,
    Timeout,
)

OUTAGE_ERRORS: Final[tuple[type[BaseException], ...]] = (
    APIConnectionError,
    Timeout,
    ServiceUnavailableError,
    InternalServerError,
    BadGatewayError,
)
"""litellm's types that mean an outage when the chain holds no ``httpx`` error to read."""
SERVER_ERRORS: Final = frozenset({500, 502, 503, 504})
AUTH_STATUSES: Final = frozenset({401, 403})


def _chain(error: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _cause(error: BaseException) -> Literal["transport", "server", "auth", "other"] | None:
    """What the ``httpx`` error in the chain says, or None if there is none."""
    for link in _chain(error):
        if isinstance(link, httpx.UnsupportedProtocol):
            return "other"
        if isinstance(link, httpx.TransportError):
            return "transport"
        if isinstance(link, httpx.HTTPStatusError):
            status = link.response.status_code
            if status in SERVER_ERRORS:
                return "server"
            return "auth" if status in AUTH_STATUSES else "other"
    return None


def is_outage(error: BaseException) -> bool:
    cause = _cause(error)
    if cause is not None:
        return cause in ("transport", "server")
    return isinstance(error, OUTAGE_ERRORS)


def is_auth_failure(error: BaseException) -> bool:
    cause = _cause(error)
    if cause is not None:
        return cause == "auth"
    return isinstance(error, AuthenticationError)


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

    def unsubscribe(self, listener: Callable[[HealthChange], None]) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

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
