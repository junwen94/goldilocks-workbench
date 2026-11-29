"""Where a result the output cap cut is kept whole (plan, M1: "valid-JSON output caps with a pointer to the full
result"; D10).

D10 keeps full results in AiiDA or the task's folder. Chat and Ada have neither, so until their own milestones
decide, they keep them in a ``MemoryStore``, in the process's memory, where nothing reads them yet (plan, owner's
decision 24). The dispatch path takes any ``ResultStore``, and every runner must give one; a store for the task's
folder comes with the agent's tasks. A reference names its content, so the same result kept twice, as when a paused
run resumes and its tool runs again (owner's decision 21), gets the same reference.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict
from typing import Final, Protocol, runtime_checkable

REFERENCE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
"""What a store's reference may be: at most 64 letters, digits and ``._:-``, a short token inside the JSON."""


@runtime_checkable
class ResultStore(Protocol):
    """Keeps the full JSON of a result whose answer to the model was cut."""

    def put(self, tool_id: str, content: str) -> str:
        """Keep the content and return its reference, which matches ``REFERENCE``."""
        ...

    def get(self, reference: str) -> str | None:
        """The content kept under the reference, or None."""
        ...


class MemoryStore:
    """The last ``capacity`` results, in this process's memory; safe to use from several threads."""

    def __init__(self, capacity: int = 128) -> None:
        if capacity < 1:
            raise ValueError("a store keeps at least one result")
        self.capacity = capacity
        self._kept: OrderedDict[str, str] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, tool_id: str, content: str) -> str:
        digest = hashlib.sha256(f"{tool_id}\n{content}".encode("utf-8", "surrogatepass")).hexdigest()
        reference = f"result-{digest[:24]}"
        with self._lock:
            self._kept[reference] = content
            self._kept.move_to_end(reference)
            while len(self._kept) > self.capacity:
                self._kept.popitem(last=False)
        return reference

    def get(self, reference: str) -> str | None:
        with self._lock:
            content = self._kept.get(reference)
            if content is not None:
                self._kept.move_to_end(reference)
            return content
