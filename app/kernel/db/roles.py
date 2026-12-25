"""Runtime role provisioning, exact grants, retirement and startup readiness.

The running app connects as an unprivileged runtime role and never performs
DDL. The privileged migration connection (``NARRE_MIGRATION_DATABASE_URL``
only, never the runtime URL) creates or updates that role, grants exactly what
the application needs and hands ownership of former objects to the privileged
owner. ``verify_database_ready`` is the runtime startup check: it reads the
Alembic head and, under ``NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1``, refuses a
privileged runtime role — it never migrates or creates anything.
"""

import logging
from contextlib import suppress
from dataclasses import dataclass, field
from os import environ
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.kernel.db.bootstrap import current_revision
from app.kernel.db.revisions import MigrationRefused, head_revision
from app.kernel.db.url import MigrationConfigurationError, resolve_migration_url

if TYPE_CHECKING:
    from collections.abc import Mapping

    from alembic.config import Config

logger = logging.getLogger(__name__)

MAX_IDENTIFIER_BYTES = 63

_GRANT_TEMPLATES = (
    "REVOKE ALL PRIVILEGES ON DATABASE {database} FROM {runtime}",
    "GRANT CONNECT ON DATABASE {database} TO {runtime}",
    "REVOKE ALL PRIVILEGES ON SCHEMA {schema} FROM {runtime}",
    "GRANT USAGE ON SCHEMA {schema} TO {runtime}",
    "REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA {schema} FROM {runtime}",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {runtime}",
    "REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA {schema} FROM {runtime}",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO {runtime}",
    "REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA {schema} FROM {runtime}",
    "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {schema} TO {runtime}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema}"
    " REVOKE ALL ON TABLES FROM {runtime}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema}"
    " GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {runtime}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema}"
    " REVOKE ALL ON SEQUENCES FROM {runtime}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema}"
    " GRANT USAGE, SELECT ON SEQUENCES TO {runtime}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema}"
    " REVOKE ALL ON FUNCTIONS FROM {runtime}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema}"
    " GRANT EXECUTE ON FUNCTIONS TO {runtime}",
)


class DatabaseNotReady(RuntimeError):  # noqa: N818  the name is the task interface
    """The runtime database is missing its migration history or is behind head."""


class PrivilegedRuntimeRole(RuntimeError):  # noqa: N818  the name is the task interface
    """NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1 refused a privileged runtime role."""


class RoleProvisioningRefused(MigrationConfigurationError):  # noqa: N818  task interface
    """The migration command will not provision or retire the requested role."""


class RuntimeConnectionRefused(MigrationRefused):
    """The runtime probe before retire failed; the former role was left unchanged."""


@dataclass(frozen=True)
class MigrationSettings:
    """The resolved privileged migration configuration."""

    migration_url: URL
    privileged_role: str
    database: str
    runtime_role: str
    runtime_password: str = field(repr=False)
    former_role: str | None


def _server_error_message(exc: BaseException, *, secrets: tuple[str, ...] = ()) -> str:
    """The server's own message for a refused DDL statement, with secrets removed.

    PostgreSQL names the cause (for example "permission denied to create
    role"); only the SQLSTATE would make an operator guess. The statement that
    carried the password is not part of ``message``, and the exact secret is
    redacted defensively before the text enters an exception.
    """
    cause = exc.__cause__ or exc
    message = getattr(cause, "message", None) or str(cause) or type(cause).__name__
    message = " ".join(str(message).split())
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[redacted]")
    if len(message) > 240:
        message = message[:237].rstrip() + "..."
    return message


def _validate_identifier(value: str, label: str) -> str:
    if not value:
        raise MigrationConfigurationError(f"{label} must not be empty")
    if "\x00" in value:
        raise MigrationConfigurationError(f"{label} must not contain NUL")
    if len(value.encode("utf-8")) > MAX_IDENTIFIER_BYTES:
        raise MigrationConfigurationError(
            f"{label} is longer than PostgreSQL's {MAX_IDENTIFIER_BYTES}-byte identifier limit"
        )
    return value


def resolve_migration_settings(env: Mapping[str, str] | None = None) -> MigrationSettings:
    """Resolve the privileged URL and the runtime role to provision.

    The migration URL is ``NARRE_MIGRATION_DATABASE_URL`` with no fallback.
    The runtime role and its password are ``NARRE_DB_USER`` and
    ``NARRE_DB_PASSWORD``; ``NARRE_FORMER_DB_USER`` optionally names a
    distinct former runtime role whose objects are reassigned. A runtime role
    equal to the privileged migration role is refused before any DDL.
    """
    source = environ if env is None else env
    migration_url = resolve_migration_url(source)
    privileged_role = _validate_identifier(
        str(migration_url.username or ""), "the privileged migration role"
    )
    database = _validate_identifier(str(migration_url.database or ""), "the migration database")

    runtime_role = _validate_identifier(
        (source.get("NARRE_DB_USER") or "").strip(), "NARRE_DB_USER (the runtime role)"
    )
    password = source.get("NARRE_DB_PASSWORD") or ""
    if not password.strip():
        raise MigrationConfigurationError(
            "NARRE_DB_PASSWORD is required to provision the runtime role; it must not be empty"
        )

    former_raw = (source.get("NARRE_FORMER_DB_USER") or "").strip()
    former_role = _validate_identifier(former_raw, "NARRE_FORMER_DB_USER") if former_raw else None

    if runtime_role.casefold() == privileged_role.casefold():
        raise RoleProvisioningRefused(
            f"the runtime role {runtime_role!r} equals the privileged migration role "
            f"{privileged_role!r}; connect the app with a dedicated unprivileged role "
            "(NARRE_DB_USER) and the migration command with its own privileged connection"
        )
    return MigrationSettings(
        migration_url=migration_url,
        privileged_role=privileged_role,
        database=database,
        runtime_role=runtime_role,
        runtime_password=password,
        former_role=former_role,
    )


async def _quote_ident(connection: AsyncConnection, name: str) -> str:
    quoted = await connection.scalar(text("SELECT quote_ident(:name)"), {"name": name})
    if quoted is None:
        raise MigrationConfigurationError("PostgreSQL refused to quote an identifier")
    return str(quoted)


async def _quote_literal(connection: AsyncConnection, value: str) -> str:
    quoted = await connection.scalar(text("SELECT quote_literal(:value)"), {"value": value})
    if quoted is None:
        raise MigrationConfigurationError("PostgreSQL refused to quote a literal")
    return str(quoted)


async def _require_head(connection: AsyncConnection, config: Config | None) -> None:
    head = head_revision(config)
    try:
        current = await current_revision(connection)
    except MigrationRefused as exc:
        raise DatabaseNotReady(str(exc)) from exc
    if current is None:
        raise DatabaseNotReady(
            "the database has no migration history; run "
            "``python -m app.kernel.db.migrate`` before starting Narrare "
            f"(expected head {head})"
        )
    if current != head:
        raise DatabaseNotReady(
            f"the database schema is at {current}, expected head {head}; run "
            "``python -m app.kernel.db.migrate`` before starting Narrare"
        )


async def _require_unprivileged_runtime(connection: AsyncConnection) -> None:
    row = (
        await connection.execute(
            text(
                "SELECT current_user, r.rolsuper, r.rolcreatedb, r.rolcreaterole,"
                " has_schema_privilege(current_user, 'public', 'CREATE'),"
                " has_database_privilege(current_user, current_database(), 'CREATE')"
                " FROM pg_roles r WHERE r.rolname = current_user"
            )
        )
    ).one_or_none()
    if row is None:
        raise DatabaseNotReady("could not read the runtime role from pg_roles")
    role, is_superuser, can_createdb, can_createrole, schema_create, database_create = row
    privileged: list[str] = []
    if is_superuser:
        privileged.append("superuser")
    if can_createdb:
        privileged.append("CREATEDB")
    if can_createrole:
        privileged.append("CREATEROLE")
    if schema_create:
        privileged.append("CREATE on schema public")
    if database_create:
        privileged.append("CREATE on database")
    if privileged:
        raise PrivilegedRuntimeRole(
            f"runtime role {role!r} is privileged ({', '.join(privileged)}); "
            "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1 refuses it — connect as the dedicated "
            "runtime role with CONNECT, schema USAGE, table DML and sequence usage only"
        )


async def verify_database_ready(
    database_url: str,
    *,
    config: Config | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    """Verify startup readiness: migration head only, no DDL and no migration.

    A missing or behind head is a named ``DatabaseNotReady``. With
    ``NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`` a role that is superuser, has
    CREATEDB/CREATEROLE, or may CREATE in the public schema or database is
    refused as ``PrivilegedRuntimeRole``.
    """
    source = environ if env is None else env
    strict = (source.get("NARRE_REQUIRE_UNPRIVILEGED_RUNTIME") or "").strip() == "1"
    engine = create_async_engine(database_url, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            await _require_head(connection, config)
            if strict:
                await _require_unprivileged_runtime(connection)
    finally:
        await engine.dispose()


async def provision_runtime_role(
    connection: AsyncConnection,
    *,
    privileged_role: str,
    runtime_role: str,
    password: str,
) -> bool:
    """Create or update the runtime login without superuser/admin attributes.

    Returns whether the role was newly created. The password never appears in
    a log line or an error message.
    """
    if runtime_role.casefold() == privileged_role.casefold():
        raise RoleProvisioningRefused(
            f"the runtime role {runtime_role!r} equals the privileged migration role"
        )
    exists = (
        await connection.scalar(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": runtime_role}
        )
        is not None
    )
    role_sql = await _quote_ident(connection, runtime_role)
    password_sql = await _quote_literal(connection, password)
    attributes = f"LOGIN PASSWORD {password_sql} NOSUPERUSER NOCREATEDB NOCREATEROLE"
    statement = (
        f"ALTER ROLE {role_sql} {attributes}" if exists else f"CREATE ROLE {role_sql} {attributes}"
    )
    try:
        await connection.execute(text(statement))
    except SQLAlchemyError as exc:
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        action = "update" if exists else "create"
        reason = _server_error_message(exc, secrets=(password,))
        raise RoleProvisioningRefused(
            f"could not {action} runtime role {runtime_role!r}"
            f" (SQLSTATE {sqlstate or type(exc).__name__}: {reason})"
        ) from None
    return not exists


async def grant_runtime_privileges(
    connection: AsyncConnection,
    *,
    database: str,
    privileged_role: str,
    runtime_role: str,
) -> None:
    """Apply the exact runtime grants and privileged-owner default privileges."""
    quoted = {
        "database": await _quote_ident(connection, database),
        "schema": await _quote_ident(connection, "public"),
        "owner": await _quote_ident(connection, privileged_role),
        "runtime": await _quote_ident(connection, runtime_role),
    }
    try:
        for template in _GRANT_TEMPLATES:
            await connection.execute(text(template.format(**quoted)))
    except SQLAlchemyError as exc:
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        reason = _server_error_message(exc)
        raise RoleProvisioningRefused(
            f"could not grant runtime privileges to {runtime_role!r}"
            f" (SQLSTATE {sqlstate or type(exc).__name__}: {reason})"
        ) from None


async def reassign_owned_objects(
    connection: AsyncConnection,
    *,
    former_role: str,
    privileged_role: str,
) -> bool:
    """Hand objects owned by a distinct former role to the privileged owner."""
    if former_role.casefold() == privileged_role.casefold():
        return False
    exists = await connection.scalar(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": former_role}
    )
    if exists is None:
        logger.info("former role %s not found; nothing to reassign", former_role)
        return False
    former_sql = await _quote_ident(connection, former_role)
    owner_sql = await _quote_ident(connection, privileged_role)
    try:
        await connection.execute(text(f"REASSIGN OWNED BY {former_sql} TO {owner_sql}"))
    except SQLAlchemyError as exc:
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        reason = _server_error_message(exc)
        raise RoleProvisioningRefused(
            f"could not reassign objects owned by {former_role!r} to {privileged_role!r}"
            f" (SQLSTATE {sqlstate or type(exc).__name__}: {reason})"
        ) from None
    return True


async def retire_former_role(
    *,
    privileged_url: str,
    runtime_url: str,
    former_role: str,
    config: Config | None = None,
) -> None:
    """Set a former role to NOLOGIN only after proving the runtime connection.

    The runtime connection must answer ``SELECT 1`` and be at the migration
    head; a failed probe leaves the former role untouched. Rollback is the
    documented ``ALTER ROLE <role> LOGIN PASSWORD '<retained former password>'``
    run with the privileged connection before any further step.
    """
    _validate_identifier(former_role, "the former role")
    runtime_engine = create_async_engine(runtime_url, hide_parameters=True)
    try:
        try:
            async with runtime_engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
                await _require_head(connection, config)
                runtime_role = str(await connection.scalar(text("SELECT current_user")))
        except (OSError, SQLAlchemyError) as exc:
            parsed_runtime = make_url(runtime_url)
            secrets = tuple(
                value
                for value in (parsed_runtime.password, runtime_url)
                if isinstance(value, str) and value
            )
            reason = _server_error_message(exc, secrets=secrets)
            raise RuntimeConnectionRefused(
                f"runtime database probe for retiring {former_role!r} failed: {reason}"
            ) from None
    finally:
        await runtime_engine.dispose()

    privileged = make_url(privileged_url)
    privileged_role = str(privileged.username or "")
    if former_role.casefold() == runtime_role.casefold():
        raise RoleProvisioningRefused(
            f"refusing to retire {former_role!r}: it is the active runtime role"
        )
    if privileged_role and former_role.casefold() == privileged_role.casefold():
        raise RoleProvisioningRefused(
            f"refusing to retire {former_role!r}: it is the privileged migration role"
        )

    lock_engine = create_async_engine(
        privileged_url, isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    try:
        async with lock_engine.connect() as connection:
            await connection.execute(
                text("SELECT pg_advisory_lock(hashtext('narrare_migrations'))")
            )
            try:
                exists = await connection.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
                    {"role": former_role},
                )
                if exists is None:
                    raise RoleProvisioningRefused(f"former role {former_role!r} does not exist")
                role_sql = await _quote_ident(connection, former_role)
                await connection.execute(text(f"ALTER ROLE {role_sql} NOLOGIN"))
            finally:
                with suppress(Exception):
                    await connection.execute(
                        text("SELECT pg_advisory_unlock(hashtext('narrare_migrations'))")
                    )
    finally:
        await lock_engine.dispose()
    logger.info("retired former role %s (NOLOGIN)", former_role)
