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

The suites never create the database themselves: the repo-root conftest's
``schema_owner`` fixture does, once per process, on demand — and the suites'
``schema`` fixtures depend on it explicitly. ``rebuild_schema`` and
``reset_tables`` refuse to run without that owner (``SchemaOwnerNotLoaded``)
before any connection, so a suite whose wiring forgot the dependency fails
closed instead of resetting a database whose lifetime nobody manages.
"""

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.kernel.db.testsupport import (
    admin_name_lock,
    require_owned_name,
    require_unattached,
    url_for,
    verify_registered_target,
)

_LOCK_CONFLICT_SQLSTATES = frozenset({"55P03", "40P01"})
"""lock_not_available and deadlock_detected: the reset must retry, not fail."""


def _is_lock_conflict(error: Exception) -> bool:
    orig = getattr(error, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in _LOCK_CONFLICT_SQLSTATES


class SchemaOwnerNotLoaded(RuntimeError):  # noqa: N818  the name is the plan interface
    """A shared-schema reset ran without the repo-root session owner.

    The repo-root conftest's ``schema_owner`` fixture creates the process's
    shared test database before the first reset fixture runs. A suite whose
    ``schema`` fixture forgot that dependency would reset a database whose
    lifetime nobody manages — the reset fails closed here instead. The owner
    is on demand, so this is a test wiring error, not a server error.
    """


_owner_loaded = False


def activate_schema_owner() -> None:
    """Record that this process's schema owner has created the shared database.

    The repo-root ``schema_owner`` fixture calls this once ``ensure_database``
    succeeded and before control returns to the requesting fixture, so the
    first reset finds the owner standing. Synthetic child processes that prove
    a reset against their own owned database call it too. Test infrastructure,
    not a product API.
    """
    global _owner_loaded
    _owner_loaded = True


def require_schema_owner(context: str) -> None:
    """Refuse a shared-schema reset whose owner this process never loaded."""
    if not _owner_loaded:
        raise SchemaOwnerNotLoaded(
            f"{context} refused: this process has not loaded the schema owner "
            "(the repo-root conftest's schema_owner fixture)"
        )


async def rebuild_schema(database: str) -> None:
    """Rebuild the owned shared database's schema from the models.

    The owner must have created ``database`` first (``schema_owner`` ->
    ``activate_schema_owner``); without it the reset fails closed before any
    connection. This is the suites' path instead of a direct ``reset_schema``
    call, so a suite cannot rebuild a database the session does not own.
    """
    require_schema_owner("rebuild_schema")
    from app.kernel.db.init import reset_schema

    await reset_schema(url_for(database))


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
    # The owner check stands behind the guard's own refusals (attach,
    # unregistered name) and before any connection: the lock below is the
    # first one this helper opens.
    require_schema_owner("reset_tables")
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
        for attempt in range(5):
            try:
                # A concurrent test transaction can deadlock the truncate's
                # lock sweep; bounded lock waits plus a retry after rollback
                # keep one victim from failing the whole setup.
                await session.execute(text("SELECT set_config('lock_timeout', '500ms', true)"))
                # Rollback released the verified connection; the next
                # transaction may hold a different pooled one, so the
                # ownership check repeats on this attempt's connection.
                await verify_registered_target(await session.connection(), name, "reset_tables")
                if tables:
                    await session.execute(
                        text("TRUNCATE " + ", ".join(f'"{table}"' for table in tables) + " CASCADE")
                    )
                session.add(User(id=LOCAL_USER_ID))
                await session.commit()
                break
            except DBAPIError as error:
                await session.rollback()
                if attempt == 4 or not _is_lock_conflict(error):
                    raise
