"""Every model call counted, by role, with a local event log (plan, M2: "per-role call and token counters always on with
a local event log"; D11: "Evaluations count every model call and token, helpers included"; hooks 5 and 13).

The counters count attempts, not requests: an attempt that failed and was tried again counts twice, once as a retry
(the plan's proof, "counters count retries"). A reply that reports no usage counts as a call with tokens unknown, so a
total is never quietly low. The event log is a JSON Lines file on the user's machine, one line per attempt, readable
only by its owner (0600); it holds the role, the model, the outcome and the counts, never a message, a key or a
token.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, NonNegativeInt

Outcome = Literal["ok", "error"]


class RoleUsage(BaseModel):
    """One role's counts since the meter started."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    calls: NonNegativeInt = 0
    """Attempts sent, retries included."""
    retries: NonNegativeInt = 0
    """Attempts that repeated an earlier failed attempt of the same request."""
    failures: NonNegativeInt = 0
    input_tokens: NonNegativeInt = 0
    output_tokens: NonNegativeInt = 0
    unknown_usage: NonNegativeInt = 0
    """Successful attempts whose reply reported no token counts."""
    replayed: NonNegativeInt = 0
    """Attempts answered from a recording (``models.recorded``), which reached no model."""


@dataclass(frozen=True)
class Attempt:
    """One attempt, as the event log records it."""

    role: str
    model: str
    attempt: int
    """1 for the first attempt of a request, 2 for its first retry, and so on."""
    outcome: Outcome
    seconds: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None
    """The error's class name, never its message, which may quote the request."""
    mode: Literal["live", "record", "replay"] = "live"


class EventLog:
    """Appends one JSON line per attempt to a file only its owner can read; safe from several threads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def write(self, attempt: Attempt) -> None:
        line = json.dumps({"at": datetime.now(UTC).isoformat(), **attempt.__dict__}, sort_keys=True) + "\n"
        with self._lock:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.fchmod(descriptor, 0o600)
                os.write(descriptor, line.encode("utf-8"))
            finally:
                os.close(descriptor)


class UsageMeter:
    """The per-role counters, always on, and the event log if one is given; safe from several threads."""

    def __init__(self, log: EventLog | None = None) -> None:
        self.log = log
        self._lock = threading.Lock()
        self._counts: dict[str, dict[str, int]] = {}

    def record(self, attempt: Attempt) -> None:
        with self._lock:
            counts = self._counts.setdefault(attempt.role, dict.fromkeys(RoleUsage.model_fields, 0))
            counts["calls"] += 1
            if attempt.attempt > 1:
                counts["retries"] += 1
            if attempt.mode == "replay":
                counts["replayed"] += 1
            if attempt.outcome == "error":
                counts["failures"] += 1
            elif attempt.input_tokens is None or attempt.output_tokens is None:
                counts["unknown_usage"] += 1
            else:
                counts["input_tokens"] += attempt.input_tokens
                counts["output_tokens"] += attempt.output_tokens
        if self.log is not None:
            self.log.write(attempt)

    def snapshot(self) -> dict[str, RoleUsage]:
        """Every role's counts now."""
        with self._lock:
            return {role: RoleUsage(**counts) for role, counts in sorted(self._counts.items())}


def token_counts(usage: Mapping[str, Any] | None) -> tuple[int | None, int | None]:
    """The input and output tokens in a litellm usage record, or ``(None, None)`` if it has none."""
    if not usage:
        return None, None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if isinstance(prompt, int) and isinstance(completion, int):
        return prompt, completion
    return None, None


class Stopwatch:
    """Seconds since it was made, for an attempt's duration."""

    def __init__(self) -> None:
        self._start = time.monotonic()

    def seconds(self) -> float:
        return round(time.monotonic() - self._start, 3)
