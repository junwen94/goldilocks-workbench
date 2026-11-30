"""The store's SQLite file: readable only by its owner, with a schema version and migrations (plan, M2: "store (owner
and project keys with one default each, schema version, migrations, 0600 files ...)").

One file holds the store's tables and LangGraph's checkpoints, as in the predecessor (one file, never split from the
checkpointer), each through a connection of its own; SQLite's write-ahead log makes two connections to one file safe
for this traffic. The folder is made 0700 and the file 0600 before SQLite opens it, and an existing file with wider
permissions is narrowed; SQLite gives its ``-wal`` and ``-shm`` files the database file's permissions.

The schema version is a row of the store's own table, ``schema_version``, not SQLite's ``user_version``, which belongs
to the whole file. Each migration runs once, in order, in one transaction with the version it sets. A file whose
version is newer than this code's last migration is refused (``StoreTooNew``) rather than written by older code, as
after a rollback of the backend (D24).
"""

from __future__ import annotations

import os
import stat
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import aiosqlite


@dataclass(frozen=True)
class Migration:
    version: int
    purpose: str
    sql: str


MIGRATIONS: Final[tuple[Migration, ...]] = (
    Migration(
        1,
        "owners, projects and conversations, keyed by owner and project, one default each",
        """
        CREATE TABLE owners (
            key TEXT PRIMARY KEY CHECK (length(key) BETWEEN 1 AND 128),
            is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX one_default_owner ON owners (is_default) WHERE is_default = 1;

        CREATE TABLE projects (
            owner TEXT NOT NULL REFERENCES owners (key) ON DELETE CASCADE,
            key TEXT NOT NULL CHECK (length(key) BETWEEN 1 AND 128),
            name TEXT NOT NULL,
            color TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
            created_at TEXT NOT NULL,
            PRIMARY KEY (owner, key)
        );
        CREATE UNIQUE INDEX one_default_project ON projects (owner) WHERE is_default = 1;

        CREATE TABLE conversations (
            thread_id TEXT PRIMARY KEY CHECK (length(thread_id) BETWEEN 1 AND 128),
            owner TEXT NOT NULL,
            project TEXT NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (owner, project) REFERENCES projects (owner, key) ON DELETE CASCADE
        );
        CREATE INDEX conversations_by_owner ON conversations (owner, project, updated_at);
        """,
    ),
)


class StoreTooNew(RuntimeError):
    """The store was written by newer code than this; it is left as it is."""

    def __init__(self, found: int, known: int) -> None:
        super().__init__(f"the store's schema version is {found}, newer than this version's {known}")
        self.found = found
        self.known = known


def latest_version() -> int:
    return MIGRATIONS[-1].version if MIGRATIONS else 0


def prepare(path: Path) -> None:
    """Make the folder 0700 and the file 0600, creating them if needed; narrow an existing file's permissions."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if stat.S_IMODE(os.fstat(descriptor).st_mode) != 0o600:
            os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


async def connect(path: Path) -> aiosqlite.Connection:
    """A connection to the prepared file, in write-ahead-log mode, with foreign keys on."""
    prepare(path)
    db = await aiosqlite.connect(path)
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA busy_timeout=5000")
    await db.execute("PRAGMA foreign_keys=ON")
    db.row_factory = aiosqlite.Row
    return db


async def schema_version(db: aiosqlite.Connection) -> int:
    await db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    cursor = await db.execute("SELECT version FROM schema_version")
    rows = list(await cursor.fetchall())
    if len(rows) > 1:
        raise RuntimeError("the store's schema_version table has more than one row")
    return int(rows[0][0]) if rows else 0


async def migrate(db: aiosqlite.Connection, migrations: tuple[Migration, ...] = MIGRATIONS) -> int:
    """Run the migrations the file has not had, in order; return the version it is at."""
    known = migrations[-1].version if migrations else 0
    found = await schema_version(db)
    await db.commit()
    if found > known:
        raise StoreTooNew(found, known)
    for migration in migrations:
        if migration.version <= found:
            continue
        await db.execute("BEGIN IMMEDIATE")
        try:
            for statement in _statements(migration.sql):
                await db.execute(statement)
            await db.execute("DELETE FROM schema_version")
            await db.execute("INSERT INTO schema_version (version) VALUES (?)", (migration.version,))
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
        found = migration.version
    return found


@asynccontextmanager
async def open_database(path: Path) -> AsyncIterator[aiosqlite.Connection]:
    """The store's connection, migrated to this code's schema; closed on exit."""
    db = await connect(path)
    try:
        await migrate(db)
        yield db
    finally:
        await db.close()


def _statements(sql: str) -> list[str]:
    """A migration's statements, one by one: ``executescript`` would commit the transaction first."""
    return [statement.strip() for statement in sql.split(";") if statement.strip()]
