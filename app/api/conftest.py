"""The API suite reads the shared test database; its tables must exist.

Other suites rebuild that schema from the models; this one only needs the
tables to be there and the migration history at head — the lifespan checks the
head and never migrates or runs DDL itself. A models-built suite on the same
xdist worker leaves the shared database without ``alembic_version``, so the
session fixture brings the database to head once and a cheap per-test check
runs ``init_schema`` again whenever the head drifted.
"""

import os
from asyncio import run
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# A test suite must not write backups; the backup path has its own tests
# (app/kernel/db/tests/test_migrations.py).
os.environ["NARRE_MIGRATION_BACKUP"] = "skip"

from app.api.main import app
from app.kernel.db.testsupport import require_unattached, test_database, url_for

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Callable, Generator

    from fastapi import FastAPI

DATABASE = test_database()

_ORIGINAL_LIFESPAN = app.router.lifespan_context


@asynccontextmanager
async def _drained_lifespan(app_instance: FastAPI) -> AsyncGenerator[None]:
    """Run the app's lifespan, then drain the shared pool on its own loop.

    Startup's migration and the worker's reset leave connections in the shared
    engine's pool, owned by the loop the lifespan runs on (the TestClient's
    portal). The app's own shutdown stops the lane but never disposes that
    engine. Draining in this wrapper's ``finally`` runs on the portal loop
    while it is still alive — including when startup fails, the path that used
    to raise inside ``__enter__`` and tear the portal down before any fixture
    code could drain (#501).
    """
    from app.kernel.db.session import engine
    from app.kernel.jobs.runtime import stop_worker

    try:
        async with _ORIGINAL_LIFESPAN(app_instance):
            yield
    finally:
        try:
            await stop_worker(app_instance)
        finally:
            # The drain is not conditional on a clean lane shutdown: a raising
            # stop_worker must not skip the pool disposal #501 is about.
            await engine.dispose()


# Every TestClient in this suite runs the wrapped lifespan, so both the clean
# and the refused-startup paths drain on the loop that owns the connections.
app.router.lifespan_context = _drained_lifespan


async def _database_at_head(database_url: str) -> bool:
    """Whether the worker database carries an Alembic head row.

    One catalog probe plus one row read: a models-built suite rebuilds the same
    per-worker database through `reset_schema` and leaves no `alembic_version`
    behind, so the API suite must not trust the session fixture's earlier head.
    """
    from app.kernel.db.migrate import head_revision

    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            present = await connection.scalar(
                text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
            )
            if not present:
                return False
            revisions = [
                str(row[0])
                for row in (
                    await connection.execute(text("SELECT version_num FROM alembic_version"))
                ).fetchall()
            ]
            return revisions == [head_revision()]
    finally:
        await engine.dispose()


async def ensure_database_head() -> None:
    """Bring the shared test database to the history's head when it drifted."""
    database_url = url_for(DATABASE)
    if await _database_at_head(database_url):
        return
    from app.kernel.db.init import init_schema

    await init_schema(database_url)


@pytest.fixture(scope="session", autouse=True)
def schema(schema_owner: None) -> None:
    """Bring the shared test database to the history's head."""
    run(ensure_database_head())


@pytest.fixture(autouse=True)
def _head_before_each_api_test() -> None:
    """Start every API test at head, whatever suite this xdist worker ran before.

    Capability and kernel suites rebuild the worker database from the models
    (no `alembic_version`); under xdist an API test can land after such a
    suite on the same worker. Re-checking cheaply here keeps the API suite
    independent of the scheduler, and the hook/lane tests stub the readiness
    check separately.
    """
    run(ensure_database_head())


async def clean_worker_tables() -> None:
    """Empty the tables the background lane writes.

    Many API tests drive the app through ``ASGITransport``, without a lifespan,
    so a test that enqueues work leaves the job queued. The next test's client
    fixture starts the real lifespan and worker, which claims any queued row
    with no user filter: a leftover would run under the wrong test and pollute
    its ``_evidence()`` checks. Truncating only the lane's own tables leaves
    every suite's user, novel and configuration seeding untouched.
    """
    require_unattached("the API worker-table cleanup")
    from app.kernel.db.session import Session

    async with Session() as session:
        await session.execute(text("TRUNCATE jobs, llm_attempt_keys, llm_usage_daily"))
        await session.commit()


@pytest.fixture(autouse=True)
async def _clean_worker_tables_before_each_api_test(
    _head_before_each_api_test: None,
) -> None:
    """Start every API test with no jobs or LLM audit rows from the last one.

    Setup-only, deliberately: the previous test's client fixture has already
    exited and stopped its worker before this test's setup runs, so no lane can
    race the truncate, and the next client fixture drains the shared pool
    before its own lifespan starts.
    """
    await clean_worker_tables()


async def _empty_the_shared_pool() -> None:
    """Dispose the shared engine's pool on the session loop.

    Connections in the pool belong to whichever loop checked them out — the
    session loop's earlier async tests, or a previous client's portal. A
    client's portal starts the lifespan on its own loop, and asyncpg refuses
    a foreign loop's connection outright. Emptying the pool here, while the
    session loop is alive to close what it owns, makes every client start
    fresh; the next session-loop user simply reconnects.
    """
    from app.kernel.db.session import engine

    await engine.dispose()


@pytest.fixture
async def client() -> AsyncIterator[TestClient]:
    """The started app on the shared database at the history's head.

    The lifespan verifies the head and runs no schema changes; the session
    fixture already brought the database there. The wrapped lifespan drains
    the pool on the portal loop at shutdown.
    """
    await _empty_the_shared_pool()
    with TestClient(app, base_url="http://localhost") as started:
        yield started


@pytest.fixture
async def client_factory() -> AsyncIterator[Callable[[], AbstractContextManager[TestClient]]]:
    """Start the app on demand: a test can drift the database first, then
    catch whatever startup says about it — ``__enter__`` runs the lifespan
    and propagates its error. A started app drains on the portal loop through
    the wrapped lifespan; a refused startup drains there too, because the
    wrapper's ``finally`` runs before Starlette tears its portal down."""

    await _empty_the_shared_pool()

    @contextmanager
    def factory() -> Generator[TestClient]:
        with TestClient(app, base_url="http://localhost") as started:
            yield started

    yield factory
