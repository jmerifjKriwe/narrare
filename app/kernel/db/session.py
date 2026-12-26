"""Async engine and session factory for the runtime connection.

The connection is resolved once at import — from ``NARRE_DATABASE_URL``, else the
``NARRE_DB_*`` parts, else the development database (see
:mod:`app.kernel.db.url`) — so a test sets its variables before the app is
imported, which the E2E and integration conftest do. The app only ever uses
this runtime role; the privileged ``NARRE_MIGRATION_DATABASE_URL`` is read
solely by ``python -m app.kernel.db.migrate``.
"""

from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.kernel.db.url import resolve

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

CONFIG = resolve()
"""Where the connection came from, and its URL; ``main`` logs ``source`` at startup."""

DATABASE_URL = CONFIG.url.render_as_string(hide_password=False)
"""The rendered runtime URL; never handed to migrations as a privileged connection."""

# Bound values include manuscript text; keep them out of SQL exception logs.
engine = create_async_engine(DATABASE_URL, pool_pre_ping=True, hide_parameters=True)
Session = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with Session() as session:
        yield session
