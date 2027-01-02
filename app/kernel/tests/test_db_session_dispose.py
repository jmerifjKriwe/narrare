"""The shared engine is disposed at session end (#966).

Kernel and capability suites talk through ``app.kernel.db.session``'s
module-level engine. Without a session teardown it keeps pooled asyncpg
connections alive past the event loop, which surfaces as an intermittent
``ResourceWarning`` at interpreter shutdown.
"""

import contextlib
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db.url import resolve

if TYPE_CHECKING:
    from asyncio import Runner


def test_the_root_conftest_disposes_the_shared_engine_at_session_end(
    _session_scoped_runner: Runner,
    schema_owner: None,
) -> None:
    """The safety net disposes the shared engine, not just decorates it.

    The shared database exists because this test asks the repo-root owner for
    it: no suite fixture rebuilds a schema here, but the engine's URL must
    name an existing database (T2 made creation on demand).

    Driven on the real session runner, idle between phases: the fixture's
    teardown disposes from a worker thread onto that loop (#1296), which
    is the state at real session teardown — driving it from inside a
    running loop would exercise a shape pytest never produces, and
    disposing on any other loop would foreign-close the pooled
    connections the suite itself opened on this one.
    """
    import app.conftest as root_conftest
    from app.kernel.db.session import engine

    fixture = root_conftest._dispose_shared_engine  # pyright: ignore[reportPrivateUsage]
    marker = fixture._fixture_function_marker  # pyright: ignore[reportPrivateUsage]
    assert marker.scope == "session"
    assert marker.autouse is True

    async def connect_and_count() -> int:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return engine.pool.checkedin()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportUnknownVariableType]

    dispose = fixture._fixture_function(_session_scoped_runner)  # pyright: ignore[reportPrivateUsage]
    next(dispose)
    try:
        assert _session_scoped_runner.run(connect_and_count()) >= 1
    finally:
        with contextlib.suppress(StopIteration):
            next(dispose)

    checkedin_after: int = engine.pool.checkedin()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportAssignmentType,reportUnknownVariableType]
    assert checkedin_after == 0


async def test_a_used_engine_leaves_no_checked_out_connections_after_dispose(
    schema_owner: None,
) -> None:
    """Disposing a used engine drains the pool — the mechanism #966 relies on.

    The shared database exists because this test asks the repo-root owner for
    it: no suite fixture rebuilds a schema here, but the engine's URL must
    name an existing database (T2 made creation on demand).
    """
    engine = create_async_engine(resolve().url.render_as_string(hide_password=False))
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        checkedin: int = engine.pool.checkedin()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportAssignmentType,reportUnknownVariableType]
        assert checkedin >= 1
    finally:
        await engine.dispose()

    checkedout: int = engine.pool.checkedout()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportAssignmentType,reportUnknownVariableType]
    checkedin_after: int = engine.pool.checkedin()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportAssignmentType,reportUnknownVariableType]
    assert checkedout == 0
    assert checkedin_after == 0
