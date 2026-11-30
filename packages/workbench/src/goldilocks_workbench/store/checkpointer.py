"""LangGraph's checkpointer on the store's file: AsyncSqliteSaver with ``pickle_fallback=False``, on one event loop
(plan, M2: "AsyncSqliteSaver with `pickle_fallback=False` on one loop"; D3: "State across pauses: a checkpointer";
D33).

``pickle_fallback`` is already off by default in langgraph-checkpoint 4.3.2 (S4, item 5); it is set here anyway, so
that a change of that default cannot turn on loading pickles from the file. Pickle is not the only way a checkpoint
can run code: by default the serializer's msgpack extensions rebuild any ``module.callable(argument)`` a checkpoint
names (langgraph-checkpoint 4.3.2, ``serde/jsonplus.py``: ``allowed_msgpack_modules=True`` unless
``LANGGRAPH_STRICT_MSGPACK`` is set), so a planted checkpoint could call ``os.system``. The serializer here is strict
(``allowed_msgpack_modules=None``): only LangGraph's list of safe types and the types a graph's state declares are
rebuilt. The saver keeps the loop it was made on and
must be used from that loop alone: code on another thread calls its synchronous methods, which hand the work to that
loop, and code on the loop's thread uses only the asynchronous ones, since a synchronous call there raises (S4, item 5:
a second loop either raised errors or stalled; ``changes/2026-11-25-workbench/spikes/S4-interrupts-resume.md``). So
it is opened inside the server's lifespan, on the server's loop, and every graph of the process shares it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from goldilocks_workbench.store.database import connect


def serializer() -> JsonPlusSerializer:
    """The checkpoints' serializer: never pickle, and rebuild only safe and declared types."""
    return JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=None)


@asynccontextmanager
async def open_checkpointer(path: Path) -> AsyncIterator[AsyncSqliteSaver]:
    """The checkpointer on the store's file, bound to the running loop; closed on exit."""
    db = await connect(path)
    try:
        saver = AsyncSqliteSaver(db, serde=serializer())
        await saver.setup()
        yield saver
    finally:
        await db.close()
