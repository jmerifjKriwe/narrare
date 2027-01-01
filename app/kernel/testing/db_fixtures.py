"""Per-test database reset for suites that run against the models schema.

The capability unit suites rebuild the schema from the models once per session
and start every test from an empty, installed instance: all tables empty and
the local user row present, so the API answers as the local user. The table
list comes from the catalog instead of a hand-kept TRUNCATE statement: every
table but ``alembic_version`` is emptied, which keeps the reset correct when a
model adds a table. Capability suites rebuild the schema from the models, so
``alembic_version`` normally does not exist; the exception only keeps the
migration bookkeeping table from ever being truncated if a database still has
it. One cascade handles the foreign keys, so table order does not matter.
"""

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.kernel.db.testsupport import (
    admin_name_lock,
    require_owned_name,
    require_unattached,
    verify_registered_target,
)


async def reset_tables() -> None:
    """Empty every public table except ``alembic_version`` and seed the local user.

    A test that needs the uninstalled state deletes the local user again after
    this fixture has run.
    """
    require_unattached("reset_tables")
    # Imported here: the modules read their URL and define their models once,
    # after the suite's conftest has named the test database.
    from app.kernel.auth import LOCAL_USER_ID
    from app.kernel.contracts.models import User
    from app.kernel.db import session as db_session

    name = make_url(db_session.DATABASE_URL).database or ""
    require_owned_name(name, "reset_tables")
    async with (
        admin_name_lock(name, server_url=db_session.DATABASE_URL),
        db_session.Session() as session,
    ):
        connection = await session.connection()
        await verify_registered_target(connection, name, "reset_tables")
        result = await session.execute(
            text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
            )
        )
        tables = [row[0] for row in result]
        if tables:
            await session.execute(
                text("TRUNCATE " + ", ".join(f'"{table}"' for table in tables) + " CASCADE")
            )
        session.add(User(id=LOCAL_USER_ID))
        await session.commit()
