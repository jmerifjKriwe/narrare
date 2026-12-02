"""The shared engine is disposed at session end (#966).

Kernel and capability suites talk through ``app.kernel.db.session``'s
module-level engine. Without a session teardown it keeps pooled asyncpg
connections alive past the event loop, which surfaces as an intermittent
``ResourceWarning`` at interpreter shutdown.
"""

import contextlib

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db.url import resolve


async def test_the_root_conftest_disposes_the_shared_engine_at_session_end() -> None:
    """The safety net disposes the shared engine, not just decorates it."""
    import app.conftest as root_conftest
    from app.kernel.db.session import engine

    fixture = root_conftest._dispose_shared_engine  # pyright: ignore[reportPrivateUsage]
    marker = fixture._fixture_function_marker  # pyright: ignore[reportPrivateUsage]
    assert marker.scope == "session"
    assert marker.autouse is True

    dispose = fixture._fixture_function()  # pyright: ignore[reportPrivateUsage]

    await anext(dispose)
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    checkedin: int = engine.pool.checkedin()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportAssignmentType,reportUnknownVariableType]
    assert checkedin >= 1

    with contextlib.suppress(StopAsyncIteration):
        await anext(dispose)

    checkedin_after: int = engine.pool.checkedin()  # pyright: ignore[reportUnknownMemberType,reportAttributeAccessIssue,reportAssignmentType,reportUnknownVariableType]
    assert checkedin_after == 0


async def test_a_used_engine_leaves_no_checked_out_connections_after_dispose() -> None:
    """Disposing a used engine drains the pool — the mechanism #966 relies on."""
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
