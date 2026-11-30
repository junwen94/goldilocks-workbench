# Carried from stfc/goldilocks-agent src/goldilocks_agent/graph.py@ea757c7 (add_tool_call_delta, 6473803, #149).
"""Parallel tool calls in a streamed reply kept apart (plan, M2: "the carried fixes as middleware (orphan repair, single
system message, parallel-call split)"; D3's known cost; D13).

A streamed reply sends each tool call in pieces that share an ``index``, and LangChain joins the pieces of one index
into one call. The predecessor found that litellm's ``ollama_chat`` streams parallel calls whole, each with its own id,
all at index 0, which keyed by index alone ran together into one call with invalid JSON arguments
(stfc/goldilocks-agent#149). Its fix: a piece with another id starts a new call even at the same index, and a piece
without an id continues the latest call at its index.

The plan lists the split among "the carried fixes as middleware"; it runs in the model layer instead, since the pieces
are joined inside the chat model, before any middleware sees the message (the plan's row "Parallel tool-call split in
the model layer", for the owner to confirm).

Changes from the predecessor, which folded litellm's raw deltas itself: here the reply comes through ChatLiteLLM as
LangChain chunks, and the fix gives each call an index of its own before LangChain joins them. langchain-core 1.8.5
already keeps two pieces with different ids apart (``utils/_merge.py``, ``merge_lists``), but a piece without an id
joins the first call at its index, not the latest, so the fix is still needed. The predecessor kept a call's latest
name, where LangChain would join two pieces' names into one ("ff"); here a piece's name is dropped once its call has
one. S1a and S1b did not see the fault again under ChatLiteLLM, but S1a's streams were not delivered in pieces
(``changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md``, Limits), and the plan carries the fix (S1b, "What this
means for M1, M2, M6 and the budgets").
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessageChunk, BaseMessageChunk
from langchain_core.messages.tool import ToolCallChunk


class ToolCallSplitter:
    """Renumbers the tool-call pieces of one streamed reply so that each call has an index of its own."""

    def __init__(self) -> None:
        self._latest: dict[Any, int] = {}
        """The provider's index -> the index of the latest call given it."""
        self._ids: dict[int, str] = {}
        self._named: set[int] = set()
        self._next = 0

    def index_for(self, index: Any, call_id: str | None) -> int:
        """The index to give a piece that arrived with this index and id."""
        current = self._latest.get(index)
        if current is None or (call_id and self._ids.get(current) and call_id != self._ids[current]):
            current = self._next
            self._next += 1
            self._latest[index] = current
        if call_id:
            self._ids[current] = call_id
        return current

    def split(self, message: BaseMessageChunk) -> BaseMessageChunk:
        """The chunk with its tool-call pieces renumbered, and the raw calls litellm left in ``additional_kwargs``
        renumbered alike; a chunk without tool calls is returned as it is."""
        if not isinstance(message, AIMessageChunk) or not message.tool_call_chunks:
            return message
        pieces: list[ToolCallChunk] = []
        for piece in message.tool_call_chunks:
            index = self.index_for(piece.get("index"), piece.get("id"))
            name = piece.get("name")
            if name and index in self._named:
                name = None
            elif name:
                self._named.add(index)
            pieces.append(ToolCallChunk(name=name, args=piece.get("args"), id=piece.get("id"), index=index))
        extra = dict(message.additional_kwargs)
        raw = extra.get("tool_calls")
        if isinstance(raw, list) and len(raw) == len(pieces):
            extra["tool_calls"] = [
                {**call, "index": piece["index"], "function": {**call.get("function", {}), "name": piece["name"]}}
                if isinstance(call, dict) and isinstance(call.get("function"), dict)
                else {**call, "index": piece["index"]}
                if isinstance(call, dict)
                else call
                for call, piece in zip(raw, pieces, strict=True)
            ]
        fields = message.model_dump(exclude={"tool_calls", "invalid_tool_calls", "tool_call_chunks", "type"})
        return AIMessageChunk(**{**fields, "additional_kwargs": extra, "tool_call_chunks": pieces})
