"""Router discovery: a capability folder with a router.py is mounted, by convention.

The reviewer's §12.1 check: adding a capability must touch only its folder. The
probe in the fix round proves it live; this test keeps it true afterwards.

The lifespan tests live here too: startup is where the schema, the
configuration check and the jobs lane meet, so their order is pinned next to
the wiring it governs.
"""

import os
from asyncio import run
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.api import main
from app.kernel.db.migrate import head_revision
from app.kernel.db.testsupport import test_database as the_suite_database
from app.kernel.db.testsupport import url_for

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager

    from fastapi.testclient import TestClient

CAPABILITIES = Path(main.__file__).parent.parent / "capabilities"

DATABASE = the_suite_database()


async def _version_rows(database: str) -> list[str]:
    """The ``alembic_version`` rows — reading the table proves it exists."""
    engine = create_async_engine(database)
    try:
        async with engine.connect() as connection:
            # The existence probe first, then the row it guards.
            await connection.execute(text("SELECT 1 FROM alembic_version"))
            return [
                str(row[0])
                for row in (
                    await connection.execute(text("SELECT version_num FROM alembic_version"))
                ).fetchall()
            ]
    finally:
        await engine.dispose()


def test_startup_migrates_before_the_worker(client: TestClient) -> None:
    """Startup brings a models-created database under the history's control.

    The ``client`` fixture hands the lifespan a database with tables but no
    ``alembic_version`` — the shape an installation built from the models
    has. After startup the version row is back and names head, and the jobs
    worker is up: the migration ran before the worker, not after it.
    """
    assert run(_version_rows(url_for(DATABASE))) == [head_revision()]
    # The worker the lifespan starts after the migration: up, not done.
    task = main.app.state.jobs_task
    assert task is not None and not task.done()


_MISSING = object()


def test_prepare_database_runs_before_the_worker_starts(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The worker must not exist while prepare_database runs: a reordering that
    # starts it first would otherwise leave this suite green (#500).
    started: list[bool] = []
    prepared: list[bool] = []
    original_prepare = main.prepare_database
    original_start = main.start_worker

    async def patched_prepare(database_url: str) -> object:
        # The worker must not have been started yet.
        assert not started, "start_worker ran before prepare_database"
        prepared.append(True)
        return await original_prepare(database_url)

    from typing import Any

    async def patched_start(app: Any, handlers: Any) -> Any:
        started.append(True)
        return await original_start(app, handlers)

    monkeypatch.setattr(main, "prepare_database", patched_prepare)
    monkeypatch.setattr(main, "start_worker", patched_start)
    with client_factory():
        pass
    assert prepared, "prepare_database was never called"
    assert started, "worker never started"


def test_startup_refuses_a_drifted_database(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
) -> None:
    """A database whose schema no longer matches the models is refused by name.

    The drift is a dropped column on chapters; the refusal must say what
    differs — that is the message an operator can act on (design D4) — and
    the app must not come up on top of it. The history row goes too: a
    *versioned* database's drift belongs to the upgrade path, which fails on
    its own; the bootstrap branch is where startup can name the difference.
    """
    url = url_for(DATABASE)

    async def drift() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
                await connection.execute(text("ALTER TABLE chapters DROP COLUMN title"))
        finally:
            await engine.dispose()

    run(drift())
    try:
        with (
            pytest.raises(RuntimeError) as refused,
            client_factory(),
        ):
            pass
    finally:
        # pytest-randomly may run any suite next: the shared database goes
        # back to the state the session fixture left — tables from the
        # models, history at head — even if the assertions above fail.
        from app.kernel.db.init import init_schema, reset_schema

        run(reset_schema(url))
        run(init_schema(url))
    message = str(refused.value)
    assert "chapters" in message and "title" in message


def test_a_startup_failure_after_a_worker_connection_is_drained(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lifespan that fails after checkout must drain on its own loop (#501).

    The worker's first statement checks out a connection on the portal loop
    and returns it to the shared pool. If startup then fails, TestClient tears
    the portal down inside ``__enter__``; the pool keeps a connection owned by
    a closed loop unless the drain runs on that loop while it is still alive.
    """
    from asyncio import get_running_loop
    from typing import Any

    from app.kernel.db.session import Session, engine

    opened: list[Any] = []
    disposed: list[Any] = []

    async def failing_start(app: Any, handlers: Any) -> None:
        async with Session() as session:
            await session.execute(text("SELECT 1"))
            await session.commit()
            opened.append(get_running_loop())
        raise RuntimeError("startup failed after the worker connected")

    engine_type = type(engine)
    original_dispose = engine_type.dispose

    async def recording_dispose(self: Any, *args: Any, **kwargs: Any) -> None:
        if self is engine:  # only the shared pool the client's loop owns
            disposed.append(get_running_loop())
        await original_dispose(self, *args, **kwargs)

    monkeypatch.setattr(main, "start_worker", failing_start)
    monkeypatch.setattr(engine_type, "dispose", recording_dispose)

    with (
        pytest.raises(RuntimeError, match="startup failed after the worker connected"),
        client_factory(),
    ):
        pass

    assert opened, "the simulated worker never opened a connection"
    assert opened[0] in disposed, (
        "the startup failure was not drained on the loop that owned the connection"
    )


def test_a_raising_stop_worker_still_disposes_the_pool(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The drain is unconditional: a raising shutdown must not skip it (#501).

    The real lifespan's own stop_worker (``main.stop_worker``) already ran; the
    wrapper imports the runtime function fresh, so patching it there proves the
    disposal sits in a ``finally``, not after a successful stop.
    """
    from typing import Any

    from app.kernel.db.session import engine
    from app.kernel.jobs import runtime

    disposed: list[bool] = []
    engine_type = type(engine)
    original_dispose = engine_type.dispose

    async def recording_dispose(self: Any, *args: Any, **kwargs: Any) -> None:
        if self is engine:
            disposed.append(True)
        await original_dispose(self, *args, **kwargs)

    async def raising_stop(app: Any) -> None:
        raise RuntimeError("the lane refused to stop")

    monkeypatch.setattr(runtime, "stop_worker", raising_stop)
    monkeypatch.setattr(engine_type, "dispose", recording_dispose)

    with (
        pytest.raises(RuntimeError, match="the lane refused to stop"),
        client_factory(),
    ):
        pass

    assert disposed, "a raising stop_worker skipped the pool disposal"


def test_the_suite_sets_the_backup_skip() -> None:
    # Deleting the conftest's skip makes every suite run dump; retention can evict a developer's.
    assert os.environ.get("NARRE_MIGRATION_BACKUP") == "skip"


async def test_the_lifespan_starts_and_stops_the_jobs_lane() -> None:
    # The lane is part of startup: the lifespan starts the worker (whose
    # stuck-row reset writes to jobs) with whatever handlers the capability
    # convention found, and stops it without abandoning a job mid-flight. The
    # E2E stacks drive the same startup for real; this keeps the wiring honest
    # at unit speed.
    async with main.lifespan(main.app):
        task = main.app.state.jobs_task
        assert task is not None and not task.done()
    assert task.done()


def test_every_capability_with_a_router_is_mounted() -> None:
    # FastAPI mounts lazily: the built OpenAPI document is the flat route truth.
    mounted = set(main.app.openapi()["paths"])
    for folder in sorted(CAPABILITIES.iterdir()):
        if not folder.is_dir() or folder.name.startswith("_"):
            continue
        if not (folder / "router.py").exists():
            continue
        assert any(path.startswith(f"/api/{folder.name}") for path in mounted), (
            f"{folder.name} has a router.py but no mounted route"
        )


def test_the_generated_registry_names_exactly_the_mounted_capabilities() -> None:
    # The facts files and the routers are two hands writing one truth; the
    # startup cross-check in main.py refuses to boot on a disagreement, and
    # this test keeps that disagreement from ever reaching a boot.
    from app.generated import capabilities as generated

    mounted = {
        folder.name
        for folder in CAPABILITIES.iterdir()
        if folder.is_dir() and (folder / "router.py").exists()
    }
    assert {capability.id for capability in generated.CAPABILITIES} == mounted, (
        "capability folders and capability.yaml disagree: run `just generate`"
    )
