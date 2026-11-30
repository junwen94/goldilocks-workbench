"""A model's key, fetched again when it expires or is refused (plan, M2: "a self-refreshing credential option"; hook
13).

Some providers give keys that last minutes or hours (a cloud identity's access token, a group server's signed key).
A ``RefreshingCredential`` holds the current key and asks its ``fetch`` function for a new one shortly before it
expires, and once more when the provider refuses it; the model layer then sends the attempt again, counted as a
retry. ``fetch`` is plain Python that the form's configuration gives (it may read a file a helper keeps fresh); the
model layer starts no program for it, and chat and Ada have no shell (D35; ada D10). A key is a ``SecretStr``: it never
appears in a ``repr``, a log line or the event log.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, SecretStr


class Credential(BaseModel):
    """A key, and when it stops working if the provider said."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: SecretStr
    expires_at: datetime | None = None


@runtime_checkable
class CredentialSource(Protocol):
    """Gives the key for the next attempt, and a new one when the provider refused it."""

    def current(self) -> str: ...

    def refresh(self) -> str: ...


class StaticCredential:
    """A key that does not change, as most API keys are."""

    def __init__(self, key: str) -> None:
        self._key = SecretStr(key)

    def current(self) -> str:
        return self._key.get_secret_value()

    def refresh(self) -> str:
        return self.current()

    def __repr__(self) -> str:
        return "StaticCredential(key='**********')"


class RefreshingCredential:
    """A key fetched again ``margin`` before it expires, or when ``refresh`` is called; safe from several threads."""

    def __init__(
        self,
        fetch: Callable[[], Credential],
        *,
        margin: timedelta = timedelta(seconds=60),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._fetch = fetch
        self._margin = margin
        self._clock = clock
        self._lock = threading.Lock()
        self._held: Credential | None = None

    def current(self) -> str:
        with self._lock:
            held = self._held
            if held is None or (held.expires_at is not None and held.expires_at - self._margin <= self._clock()):
                held = self._held = self._fetch()
            return held.key.get_secret_value()

    def refresh(self) -> str:
        with self._lock:
            self._held = self._fetch()
            return self._held.key.get_secret_value()

    def __repr__(self) -> str:
        return f"RefreshingCredential(margin={self._margin})"
