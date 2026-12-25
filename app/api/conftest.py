"""The API suite reads the shared test database; its tables must exist.

Other suites rebuild that schema from the models; this one only needs the
tables to be there and the migration history at head — the lifespan checks the
head and never migrates or runs DDL itself, so the session fixture runs
``init_schema`` once before any test starts.
"""

import os
from asyncio import run
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

# A test suite must not write backups; the backup path has its own tests
# (app/kernel/db/tests/test_migrations.py).
os.environ["NARRE_MIGRATION_BACKUP"] = "skip"

from app.api.main import app
from app.kernel.db.testsupport import test_database, url_for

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


@pytest.fixture(scope="session", autouse=True)
def schema() -> None:
    """Bring the shared test database to the history's head."""
    from app.kernel.db.init import init_schema

    run(init_schema(url_for(DATABASE)))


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
