# Carried from stfc/goldilocks-agent src/goldilocks_agent/store.py@ea757c7, changed: owner and project keys.
"""The queryable index of projects and conversations, by owner (plan, M2: "store (owner and project keys with one
default each ...)"; hook 17: "identity only from the session; keyed records"; the carry-over list's row "Store").

The predecessor's reason for the index still holds: the checkpointer owns the messages and the graph's state, in a
form that cannot be queried, so the sidebar's list, its grouping by project and its search need tables of their own,
keyed by the same thread ID.

One ``Index`` serves every request of a server on one connection, so its methods take turns (an ``asyncio.Lock``), and
each write is one explicit transaction, rolled back if it fails or is cancelled, on a connection in autocommit mode
(``store.database.open_database``): a failed write never keeps SQLite's write lock, which would stop the
checkpointer's writes on the same file, and no method commits another's half-done work.

Changes from the predecessor:
- Every row has an owner, and every conversation a project. Each owner has one default project, and the store one
  default owner, the user of a local form. The owner always comes from the session, never from the request
  (``server``), so one owner can neither list nor touch another's rows. Chat's anonymous owners and their retention
  come with chat (M18); the predecessor's ``chat_activity`` table goes there.
- A conversation is started by ``start_conversation``, with a thread ID the store makes; ``touch_conversation`` only
  marks an existing one used, where the predecessor's created the row with the client's thread ID.
- A conversation keeps a project when its project is deleted: it moves to the owner's default project, which cannot be
  deleted. The predecessor set it to none. The foreign keys restrict deletes, so no conversation is ever deleted with
  its project.
- The predecessor's ``working_dir``, ``mode`` and ``last_viewed_at`` columns are not carried: nothing in the first
  version's plan reads them. The DFT drafts table moves with the DFT module (M3).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Final

import aiosqlite
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.store.database import schema_version

LOCAL_OWNER: Final = "local"
"""The default owner: the one user of a local form (the agent's app and container, Ada's VM)."""
DEFAULT_PROJECT: Final = "default"
TITLE_LENGTH: Final = 120


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    name: str
    color: str = ""
    description: str = ""
    is_default: bool = False
    created_at: str


class Conversation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    thread_id: str
    project: str
    title: str
    created_at: str
    updated_at: str


class NotFound(LookupError):
    """No such row for this owner; another owner's row is not found either."""


class Refused(ValueError):
    """The change would break a rule of the index, such as deleting a default project."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Index:
    """The index on one connection in autocommit mode (``store.database.open_database``)."""

    def __init__(self, db: aiosqlite.Connection) -> None:
        self.db = db
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def _write(self) -> AsyncIterator[aiosqlite.Connection]:
        """One write transaction, alone on the connection; rolled back on any failure or cancellation."""
        async with self._lock:
            try:
                # Inside the try: a cancellation while BEGIN is on its way still rolls it back, after it, since the
                # connection's thread runs its requests in order.
                await self.db.execute("BEGIN IMMEDIATE")
                yield self.db
                await asyncio.shield(self.db.commit())
            except BaseException:
                await asyncio.shield(self.db.rollback())
                raise

    async def _one(self, query: str, values: tuple[Any, ...]) -> aiosqlite.Row | None:
        async with self._lock:
            cursor = await self.db.execute(query, values)
            row: aiosqlite.Row | None = await cursor.fetchone()
            return row

    async def _all(self, query: str, values: tuple[Any, ...]) -> list[aiosqlite.Row]:
        async with self._lock:
            cursor = await self.db.execute(query, values)
            return list(await cursor.fetchall())

    async def schema_version(self) -> int:
        async with self._lock:
            return await schema_version(self.db)

    # Owners.

    async def ensure_owner(self, owner: str, *, default: bool = False) -> str:
        """Create the owner and its default project if they are missing; return the owner's key."""
        now = _now()
        async with self._write() as db:
            await db.execute(
                "INSERT INTO owners (key, is_default, created_at) VALUES (?, ?, ?) ON CONFLICT (key) DO NOTHING",
                (owner, int(default), now),
            )
            await db.execute(
                "INSERT INTO projects (owner, key, name, is_default, created_at) VALUES (?, ?, ?, 1, ?) "
                "ON CONFLICT (owner, key) DO NOTHING",
                (owner, DEFAULT_PROJECT, "Default", now),
            )
        return owner

    async def default_owner(self) -> str:
        """The store's default owner, created on first use."""
        row = await self._one("SELECT key FROM owners WHERE is_default = 1", ())
        if row is not None:
            return str(row[0])
        return await self.ensure_owner(LOCAL_OWNER, default=True)

    # Projects.

    async def projects(self, owner: str) -> list[Project]:
        rows = await self._all(
            "SELECT key, name, color, description, is_default, created_at FROM projects WHERE owner = ? "
            "ORDER BY is_default DESC, created_at DESC",
            (owner,),
        )
        return [_project(row) for row in rows]

    async def default_project(self, owner: str) -> str:
        row = await self._one("SELECT key FROM projects WHERE owner = ? AND is_default = 1", (owner,))
        if row is None:
            raise NotFound(f"owner {owner!r} has no default project")
        return str(row[0])

    async def create_project(self, owner: str, name: str, color: str = "", description: str = "") -> Project:
        key = str(uuid.uuid4())
        async with self._write() as db:
            if await _fetch(db, "SELECT 1 FROM owners WHERE key = ?", (owner,)) is None:
                raise NotFound(f"no owner {owner!r}")
            await db.execute(
                "INSERT INTO projects (owner, key, name, color, description, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (owner, key, name, color, description, _now()),
            )
        return await self.project(owner, key)

    async def project(self, owner: str, key: str) -> Project:
        row = await self._one(
            "SELECT key, name, color, description, is_default, created_at FROM projects WHERE owner = ? AND key = ?",
            (owner, key),
        )
        if row is None:
            raise NotFound(f"no project {key!r}")
        return _project(row)

    async def delete_project(self, owner: str, key: str) -> None:
        """Delete a project; its conversations move to the owner's default project, which cannot be deleted."""
        async with self._write() as db:
            row = await _fetch(db, "SELECT is_default FROM projects WHERE owner = ? AND key = ?", (owner, key))
            if row is None:
                raise NotFound(f"no project {key!r}")
            if row[0]:
                raise Refused("the default project cannot be deleted")
            default = await _fetch(db, "SELECT key FROM projects WHERE owner = ? AND is_default = 1", (owner,))
            if default is None:
                raise NotFound(f"owner {owner!r} has no default project")
            await db.execute(
                "UPDATE conversations SET project = ? WHERE owner = ? AND project = ?", (default[0], owner, key)
            )
            await db.execute("DELETE FROM projects WHERE owner = ? AND key = ?", (owner, key))

    # Conversations.

    async def conversations(self, owner: str, project: str | None = None) -> list[Conversation]:
        query = "SELECT thread_id, project, title, created_at, updated_at FROM conversations WHERE owner = ?"
        values: tuple[str, ...] = (owner,)
        if project is not None:
            query += " AND project = ?"
            values = (owner, project)
        rows = await self._all(query + " ORDER BY updated_at DESC", values)
        return [Conversation(**dict(row)) for row in rows]

    async def conversation(self, owner: str, thread_id: str) -> Conversation:
        row = await self._one(
            "SELECT thread_id, project, title, created_at, updated_at FROM conversations "
            "WHERE owner = ? AND thread_id = ?",
            (owner, thread_id),
        )
        if row is None:
            raise NotFound(f"no conversation {thread_id!r}")
        return Conversation(**dict(row))

    async def start_conversation(self, owner: str, title: str, project: str | None = None) -> Conversation:
        """A new conversation with a thread ID made here, never one the client chose, in the given project or the
        owner's default one."""
        now = _now()
        thread_id = str(uuid.uuid4())
        async with self._write() as db:
            if project is None:
                row = await _fetch(db, "SELECT key FROM projects WHERE owner = ? AND is_default = 1", (owner,))
            else:
                row = await _fetch(db, "SELECT key FROM projects WHERE owner = ? AND key = ?", (owner, project))
            if row is None:
                raise NotFound(f"no project {project!r}" if project is not None else f"owner {owner!r} has none")
            await db.execute(
                "INSERT INTO conversations (thread_id, owner, project, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (thread_id, owner, str(row[0]), _title(title), now, now),
            )
        return await self.conversation(owner, thread_id)

    async def touch_conversation(self, owner: str, thread_id: str, title: str | None = None) -> None:
        """Mark a conversation used now, and retitle it if a title is given. Its project changes only through
        ``move_conversation``, so that a stale client cannot move a chat back out of its project (the predecessor's
        rule)."""
        async with self._write() as db:
            if title is None:
                cursor = await db.execute(
                    "UPDATE conversations SET updated_at = ? WHERE owner = ? AND thread_id = ?",
                    (_now(), owner, thread_id),
                )
            else:
                cursor = await db.execute(
                    "UPDATE conversations SET title = ?, updated_at = ? WHERE owner = ? AND thread_id = ?",
                    (_title(title), _now(), owner, thread_id),
                )
            if cursor.rowcount != 1:
                raise NotFound(f"no conversation {thread_id!r}")

    async def move_conversation(self, owner: str, thread_id: str, project: str) -> None:
        async with self._write() as db:
            if await _fetch(db, "SELECT 1 FROM projects WHERE owner = ? AND key = ?", (owner, project)) is None:
                raise NotFound(f"no project {project!r}")
            cursor = await db.execute(
                "UPDATE conversations SET project = ? WHERE owner = ? AND thread_id = ?", (project, owner, thread_id)
            )
            if cursor.rowcount != 1:
                raise NotFound(f"no conversation {thread_id!r}")

    async def delete_conversation(self, owner: str, thread_id: str) -> None:
        """Delete the index row. The checkpoints are the caller's to delete with the checkpointer."""
        async with self._write() as db:
            cursor = await db.execute("DELETE FROM conversations WHERE owner = ? AND thread_id = ?", (owner, thread_id))
            if cursor.rowcount != 1:
                raise NotFound(f"no conversation {thread_id!r}")


async def _fetch(db: aiosqlite.Connection, query: str, values: tuple[Any, ...]) -> aiosqlite.Row | None:
    cursor = await db.execute(query, values)
    row: aiosqlite.Row | None = await cursor.fetchone()
    return row


def _title(title: str) -> str:
    text = " ".join(title.split())
    return (text[: TITLE_LENGTH - 1] + "…") if len(text) > TITLE_LENGTH else (text or "New chat")


def _project(row: aiosqlite.Row) -> Project:
    values = dict(row)
    values["is_default"] = bool(values["is_default"])
    return Project(**values)


__all__ = [
    "DEFAULT_PROJECT",
    "LOCAL_OWNER",
    "Conversation",
    "Index",
    "NotFound",
    "Project",
    "Refused",
]
