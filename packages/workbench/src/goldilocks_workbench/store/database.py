"""The store's SQLite file: readable only by its owner, with a schema version and migrations (plan, M2: "store (owner
and project keys with one default each, schema version, migrations, 0600 files ...)").

One file holds the store's tables and LangGraph's checkpoints, as in the predecessor (one file, never split from the
checkpointer), each through a connection of its own; SQLite's write-ahead log makes two connections to one file safe
for this traffic. Before SQLite opens it, the folder is made 0700 and the file 0600, and an existing folder, file or
``-wal``, ``-shm`` or ``-journal`` file with wider permissions is narrowed; SQLite gives the files it makes the
database file's permissions.

The schema version is a row of the store's own table, ``schema_version``, not SQLite's ``user_version``, which belongs
to the whole file. Each migration runs once, in order, in one transaction with the version it sets, with foreign keys
off and checked before it commits (SQLite's way to rebuild a table), and the version is read again inside the
transaction, so two processes starting at once do not run one migration twice. A file whose version is newer than
this code's last migration is refused (``StoreTooNew``) rather than written by older code. So that a backend rolled
back to its previous lock (D24's "Rolling back") finds a store it can read, a copy of the file is kept before the
first migration that changes an existing store (``<file>.before-v<version>``, 0600); putting it back is the rollback's
work (M17), and what changed after the copy is lost then.

The index's connection runs in autocommit mode, so that only its explicit transactions write (``store.index``).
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
            owner TEXT NOT NULL REFERENCES owners (key) ON DELETE RESTRICT,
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
            FOREIGN KEY (owner, project) REFERENCES projects (owner, key) ON DELETE RESTRICT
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


SIDE_FILES: Final = ("-wal", "-shm", "-journal")


def prepare(path: Path) -> None:
    """Make the folder 0700 and the file 0600, creating them if needed; narrow the permissions of an existing folder,
    file or SQLite side file."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stat.S_IMODE(path.parent.stat().st_mode) & 0o077:
        path.parent.chmod(0o700)
    _narrow(path, create=True)
    for suffix in SIDE_FILES:
        _narrow(path.with_name(path.name + suffix), create=False)


def _narrow(path: Path, *, create: bool) -> None:
    flags = os.O_RDWR | (os.O_CREAT if create else 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileNotFoundError:
        return
    try:
        if stat.S_IMODE(os.fstat(descriptor).st_mode) != 0o600:
            os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


async def connect(path: Path, *, autocommit: bool = False) -> aiosqlite.Connection:
    """A connection to the prepared file, in write-ahead-log mode, with foreign keys on; in autocommit mode, Python's
    sqlite3 opens no transaction by itself."""
    prepare(path)
    db = await (aiosqlite.connect(path, isolation_level=None) if autocommit else aiosqlite.connect(path))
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
    if found == known:
        return found
    await db.execute("PRAGMA foreign_keys=OFF")
    try:
        for migration in migrations:
            if migration.version <= found:
                continue
            await db.execute("BEGIN IMMEDIATE")
            try:
                found = await schema_version(db)  # another process may have run it meanwhile
                if found > known:
                    raise StoreTooNew(found, known)
                if migration.version <= found:
                    await db.rollback()
                    continue
                for statement in _statements(migration.sql):
                    await db.execute(statement)
                cursor = await db.execute("PRAGMA foreign_key_check")
                broken = list(await cursor.fetchall())
                if broken:
                    raise RuntimeError(f"migration {migration.version} breaks {len(broken)} foreign key(s)")
                await db.execute("DELETE FROM schema_version")
                await db.execute("INSERT INTO schema_version (version) VALUES (?)", (migration.version,))
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
            found = migration.version
    finally:
        await db.execute("PRAGMA foreign_keys=ON")
    return found


async def keep_copy(db: aiosqlite.Connection, path: Path, version: int) -> Path:
    """Copy the store, as it is now, to ``<file>.before-v<version>``, readable only by its owner."""
    copy = path.with_name(f"{path.name}.before-v{version}")
    prepare(copy)
    async with aiosqlite.connect(copy) as target:
        await db.backup(target)
    _narrow(copy, create=False)
    return copy


@asynccontextmanager
async def open_database(
    path: Path, migrations: tuple[Migration, ...] = MIGRATIONS
) -> AsyncIterator[aiosqlite.Connection]:
    """The store's connection, in autocommit mode, migrated to this code's schema, with a copy kept first if an
    existing store is migrated; closed on exit."""
    db = await connect(path, autocommit=True)
    try:
        found = await schema_version(db)
        known = migrations[-1].version if migrations else 0
        if 0 < found < known:
            await keep_copy(db, path, known)
        await migrate(db, migrations)
        yield db
    finally:
        await db.close()


def _statements(sql: str) -> list[str]:
    """A migration's statements, one by one: ``executescript`` would commit the transaction first."""
    return [statement.strip() for statement in sql.split(";") if statement.strip()]
