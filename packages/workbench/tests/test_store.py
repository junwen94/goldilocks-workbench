# Carried from stfc/goldilocks-agent tests/test_store.py@ea757c7, changed: owner and project keys, schema version.
"""The store (plan, M2): its index by owner and project with one default each, the schema version and migrations, the
file's permissions, and the checkpointer with pickle off on one loop.

The predecessor's tests check that the index's rows round-trip; here they also check that one owner cannot reach
another's rows, and that a deleted project's conversations move to the default project instead of to none.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import stat
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import aiosqlite
import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from goldilocks_workbench.store import (
    DEFAULT_PROJECT,
    LOCAL_OWNER,
    MIGRATIONS,
    Conversation,
    Index,
    NotFound,
    Refused,
    StoreTooNew,
    latest_version,
    open_checkpointer,
    open_database,
)
from goldilocks_workbench.store.database import Migration, migrate, schema_version


def run[T](path: Path, scenario: Callable[[Index], Awaitable[T]]) -> T:
    async def go() -> T:
        async with open_database(path) as db:
            return await scenario(Index(db))

    return asyncio.run(go())


def test_create_and_list_projects(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        owner = await index.default_owner()
        await index.create_project(owner, "Perovskites", "#3b82f6", "Halide perovskite screen")
        return await index.projects(owner)

    projects = run(tmp_path / "goldilocks.db", scenario)
    assert [(p.name, p.is_default) for p in projects] == [("Default", True), ("Perovskites", False)]
    assert projects[1].description == "Halide perovskite screen"


def test_the_store_has_one_default_owner_with_one_default_project(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        first = await index.default_owner()
        second = await index.default_owner()
        await index.ensure_owner("visitor-1")
        return first, second, await index.default_project(first), await index.default_project("visitor-1")

    first, second, local_default, visitor_default = run(tmp_path / "goldilocks.db", scenario)
    assert first == second == LOCAL_OWNER
    assert local_default == visitor_default == DEFAULT_PROJECT

    async def two_defaults(index: Index) -> None:
        await index.ensure_owner("other", default=True)

    with pytest.raises(aiosqlite.IntegrityError):
        run(tmp_path / "goldilocks.db", two_defaults)


def test_touch_conversation_keeps_its_project(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        owner = await index.default_owner()
        project = await index.create_project(owner, "Perovskites", "#3b82f6")
        started = await index.start_conversation(owner, "First message", project.key)
        await index.touch_conversation(owner, started.thread_id, "First message")
        return await index.conversations(owner), project.key

    conversations, project = run(tmp_path / "goldilocks.db", scenario)
    assert len(conversations) == 1
    assert conversations[0].project == project
    assert conversations[0].title == "First message"


def test_a_conversation_starts_in_the_default_project_with_an_id_made_by_the_store(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        owner = await index.default_owner()
        return await index.start_conversation(owner, "  hi\n there  ")

    conversation = run(tmp_path / "goldilocks.db", scenario)
    assert conversation.project == DEFAULT_PROJECT
    assert conversation.title == "hi there"
    assert len(conversation.thread_id) == 36


def test_delete_project_moves_its_conversations_to_the_default_project(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        owner = await index.default_owner()
        project = await index.create_project(owner, "Perovskites", "#3b82f6")
        await index.start_conversation(owner, "hi", project.key)
        await index.delete_project(owner, project.key)
        return await index.projects(owner), await index.conversations(owner)

    projects, conversations = run(tmp_path / "goldilocks.db", scenario)
    assert [p.key for p in projects] == [DEFAULT_PROJECT]
    assert [c.project for c in conversations] == [DEFAULT_PROJECT]


def test_the_default_project_cannot_be_deleted(tmp_path: Path) -> None:
    async def scenario(index: Index) -> None:
        await index.delete_project(await index.default_owner(), DEFAULT_PROJECT)

    with pytest.raises(Refused):
        run(tmp_path / "goldilocks.db", scenario)


def test_move_conversation_and_delete(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        owner = await index.default_owner()
        started = await index.start_conversation(owner, "hi")
        project = await index.create_project(owner, "Perovskites", "#3b82f6")
        await index.move_conversation(owner, started.thread_id, project.key)
        after_move = await index.conversations(owner, project.key)
        await index.delete_conversation(owner, started.thread_id)
        return after_move, await index.conversations(owner)

    after_move, after_delete = run(tmp_path / "goldilocks.db", scenario)
    assert len(after_move) == 1
    assert after_delete == []


def test_one_owner_cannot_reach_anothers_rows(tmp_path: Path) -> None:
    async def scenario(index: Index) -> Any:
        local = await index.default_owner()
        await index.ensure_owner("visitor")
        mine = await index.start_conversation(local, "private")
        theirs_project = await index.create_project("visitor", "Theirs")
        refusals = []
        for attempt in (
            index.conversation("visitor", mine.thread_id),
            index.touch_conversation("visitor", mine.thread_id, "taken"),
            index.move_conversation("visitor", mine.thread_id, DEFAULT_PROJECT),
            index.delete_conversation("visitor", mine.thread_id),
            index.move_conversation(local, mine.thread_id, theirs_project.key),
            index.start_conversation(local, "x", theirs_project.key),
            index.delete_project(local, theirs_project.key),
        ):
            try:
                await attempt
            except NotFound:
                refusals.append(True)
        return refusals, await index.conversations("visitor"), await index.conversation(local, mine.thread_id)

    refusals, visitor_list, kept = run(tmp_path / "goldilocks.db", scenario)
    assert refusals == [True] * 7
    assert visitor_list == []
    assert (kept.title, kept.project) == ("private", DEFAULT_PROJECT)


# The file, the schema version and migrations.


def test_the_folder_and_file_are_readable_only_by_their_owner(tmp_path: Path) -> None:
    path = tmp_path / "data" / "goldilocks.db"

    async def scenario(index: Index) -> None:
        owner = await index.default_owner()
        for number in range(3):
            await index.start_conversation(owner, f"chat {number}")

    run(path, scenario)
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    for file in path.parent.iterdir():
        assert stat.S_IMODE(file.stat().st_mode) == 0o600, file.name


def test_a_file_with_wider_permissions_is_narrowed(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"
    path.touch(mode=0o644)
    path.chmod(0o644)
    run(path, lambda index: index.default_owner())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_store_is_at_the_latest_schema_version_and_migrates_once(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"

    async def go() -> tuple[int, int]:
        async with open_database(path) as db:
            first = await schema_version(db)
        async with open_database(path) as db:
            return first, await schema_version(db)

    assert asyncio.run(go()) == (latest_version(), latest_version())


def test_a_migration_runs_once_in_order_and_a_failed_one_leaves_the_version(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"
    steps = (
        Migration(1, "a", "CREATE TABLE a (x INTEGER)"),
        Migration(2, "b", "CREATE TABLE b (x INTEGER); INSERT INTO b VALUES (1)"),
    )
    broken = (*steps, Migration(3, "broken", "CREATE TABLE c (x INTEGER); INSERT INTO nowhere VALUES (1)"))

    async def go() -> tuple[int, int, list[str]]:
        async with aiosqlite.connect(path) as db:
            first = await migrate(db, steps)
            again = await migrate(db, steps)
            with pytest.raises(aiosqlite.OperationalError):
                await migrate(db, broken)
            cursor = await db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
            tables = [str(row[0]) for row in await cursor.fetchall()]
            assert await schema_version(db) == 2
            return first, again, tables

    first, again, tables = asyncio.run(go())
    assert (first, again) == (2, 2)
    assert "c" not in tables and {"a", "b"} <= set(tables)


def test_a_store_written_by_newer_code_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"
    run(path, lambda index: index.default_owner())

    async def bump() -> None:
        async with aiosqlite.connect(path) as db:
            await db.execute("UPDATE schema_version SET version = ?", (latest_version() + 1,))
            await db.commit()

    asyncio.run(bump())
    with pytest.raises(StoreTooNew):
        run(path, lambda index: index.default_owner())


# The checkpointer.


def test_the_checkpointer_never_pickles_and_shares_the_file(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"

    async def go() -> tuple[bool, list[str]]:
        async with open_database(path) as db, open_checkpointer(path) as saver:
            assert isinstance(saver, AsyncSqliteSaver)
            cursor = await db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            return saver.serde.pickle_fallback, [str(row[0]) for row in await cursor.fetchall()]  # type: ignore[attr-defined]

    pickle, tables = asyncio.run(go())
    assert pickle is False
    assert {"checkpoints", "writes", "conversations"} <= set(tables)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_checkpointer_serves_other_threads_through_its_loop_and_refuses_sync_calls_on_it(tmp_path: Path) -> None:
    """S4, item 5: a synchronous call on the saver's own loop raises; from another thread it is handed to the loop."""
    path = tmp_path / "goldilocks.db"
    config = {"configurable": {"thread_id": "t", "checkpoint_ns": ""}}

    async def go() -> tuple[bool, Any]:
        async with open_checkpointer(path) as saver:
            with pytest.raises(Exception):  # noqa: B017 - LangGraph raises InvalidStateError
                saver.get_tuple(config)  # type: ignore[arg-type]
            found: list[Any] = []
            worker = threading.Thread(target=lambda: found.append(saver.get_tuple(config)))  # type: ignore[arg-type]
            worker.start()
            while worker.is_alive():
                await asyncio.sleep(0.01)
            return bool(found), found[0]

    reached, value = asyncio.run(go())
    assert reached
    assert value is None


# The review of stage 2: transactions, foreign keys, migrations, permissions and the serializer.


def test_a_failed_write_leaves_no_lock_for_the_checkpointer(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"

    async def go() -> float:
        async with open_database(path) as db, open_checkpointer(path) as saver:
            index = Index(db)
            with pytest.raises(NotFound):
                await index.create_project("no-such-owner", "x")
            assert not db.in_transaction
            config: Any = {"configurable": {"thread_id": "t", "checkpoint_ns": ""}}
            checkpoint: Any = {
                "v": 1,
                "id": "c1",
                "ts": "2026-11-30T00:00:00+00:00",
                "channel_values": {},
                "channel_versions": {},
                "versions_seen": {},
                "updated_channels": None,
            }
            started = asyncio.get_running_loop().time()
            await saver.aput(config, checkpoint, {}, {})
            return asyncio.get_running_loop().time() - started

    assert asyncio.run(go()) < 1.0


def test_a_cancelled_write_is_rolled_back(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"

    async def go() -> list[bool]:
        async with open_database(path) as db:
            index = Index(db)
            owner = await index.default_owner()
            left_open = []
            for ticks in range(6):  # cancel at each point of the write in turn
                task = asyncio.create_task(index.start_conversation(owner, "maybe"))
                for _ in range(ticks):
                    await asyncio.sleep(0)
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                await index.conversations(owner)  # waits for the lock, so for any rollback
                left_open.append(db.in_transaction)
            return left_open

    assert asyncio.run(go()) == [False] * 6


def test_a_deleted_project_never_takes_a_conversation_with_it(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"

    async def go() -> tuple[int, int]:
        async with open_database(path) as db:
            index = Index(db)
            owner = await index.default_owner()
            projects = [await index.create_project(owner, f"p{n}") for n in range(6)]
            work: list[Awaitable[object]] = []
            for project in projects:
                work.append(index.start_conversation(owner, "racing", project.key))
                work.append(index.delete_project(owner, project.key))
            results = await asyncio.gather(*work, return_exceptions=True)
            started = sum(1 for result in results if isinstance(result, Conversation))
            return started, len(await index.conversations(owner))

    started, kept = asyncio.run(go())
    assert started == kept


def test_the_foreign_keys_restrict_deletes(tmp_path: Path) -> None:
    path = tmp_path / "goldilocks.db"

    async def go() -> None:
        async with open_database(path) as db:
            index = Index(db)
            owner = await index.default_owner()
            await index.start_conversation(owner, "kept")
            with pytest.raises(aiosqlite.IntegrityError):
                await db.execute("DELETE FROM projects WHERE owner = ?", (owner,))

    asyncio.run(go())


def test_a_migration_that_rebuilds_a_table_keeps_the_rows_that_point_to_it(tmp_path: Path) -> None:
    """SQLite's way to change a table: create a new one, copy, drop the old, rename. With foreign keys on, the drop
    would delete or refuse the rows pointing to it; the migration runs with them off and checks them before it
    commits."""
    path = tmp_path / "goldilocks.db"
    rebuild = Migration(
        2,
        "projects get a position",
        """
        CREATE TABLE projects_new (
            owner TEXT NOT NULL REFERENCES owners (key) ON DELETE RESTRICT,
            key TEXT NOT NULL, name TEXT NOT NULL, color TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '', is_default INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (owner, key));
        INSERT INTO projects_new (owner, key, name, color, description, is_default, created_at)
            SELECT owner, key, name, color, description, is_default, created_at FROM projects;
        DROP TABLE projects;
        ALTER TABLE projects_new RENAME TO projects
        """,
    )

    async def go() -> tuple[int, bool, int]:
        async with open_database(path) as db:
            index = Index(db)
            owner = await index.default_owner()
            for number in range(3):
                await index.start_conversation(owner, f"chat {number}")
        async with open_database(path, (*MIGRATIONS, rebuild)) as db:
            kept = len(await Index(db).conversations(LOCAL_OWNER))
            cursor = await db.execute("PRAGMA foreign_keys")
            on = bool((await cursor.fetchone())[0])  # type: ignore[index]
            return kept, on, await schema_version(db)

    kept, foreign_keys_on, version = asyncio.run(go())
    assert (kept, foreign_keys_on, version) == (3, True, 2)
    copy = path.with_name("goldilocks.db.before-v2")
    assert copy.exists()
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600


def test_a_migration_another_process_ran_meanwhile_is_not_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import goldilocks_workbench.store.database as database

    path = tmp_path / "goldilocks.db"
    run(path, lambda index: index.default_owner())  # the other process got there first
    real = database.schema_version
    calls = [0]

    async def stale_first(db: aiosqlite.Connection) -> int:
        calls[0] += 1
        return 0 if calls[0] == 1 else await real(db)

    monkeypatch.setattr(database, "schema_version", stale_first)

    async def go() -> int:
        async with aiosqlite.connect(path) as db:
            return await database.migrate(db)

    assert asyncio.run(go()) == latest_version()


def test_existing_folder_and_side_files_are_narrowed_and_open_files_stay_private(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    path = folder / "goldilocks.db"
    for suffix in ("-wal", "-shm"):
        side = folder / f"goldilocks.db{suffix}"
        side.touch()
        side.chmod(0o644)
        side.unlink()  # a crash's leftovers are tested below without content SQLite would misread
    stale = folder / "goldilocks.db-journal"
    stale.write_bytes(b"")
    stale.chmod(0o644)

    async def go() -> dict[str, int]:
        async with open_database(path) as db, open_checkpointer(path):
            index = Index(db)
            await index.start_conversation(await index.default_owner(), "chat")
            return {file.name: stat.S_IMODE(file.stat().st_mode) for file in folder.iterdir()}

    modes = asyncio.run(go())
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {"goldilocks.db", "goldilocks.db-wal", "goldilocks.db-shm"} <= set(modes)
    assert set(modes.values()) == {0o600}, modes


def test_a_checkpoint_naming_a_function_is_not_run(tmp_path: Path) -> None:
    """A planted checkpoint whose msgpack names ``os.getenv`` must not call it (the strict serializer)."""
    import ormsgpack

    from goldilocks_workbench.store import serializer

    planted = ormsgpack.packb(ormsgpack.Ext(0, ormsgpack.packb(("os", "getenv", "HOME"))))
    loaded = serializer().loads_typed(("msgpack", planted))
    assert loaded != os.environ.get("HOME")
