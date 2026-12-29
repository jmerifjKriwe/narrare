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
from typing import TYPE_CHECKING, Any

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.kernel.db.bootstrap import current_revision, require_supported_server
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

_BOOTSTRAP_SUPERUSER_OID = 10
"""initdb's bootstrap superuser: PostgreSQL pins system objects to it."""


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


async def _exec_ddl(connection: AsyncConnection, statement: str) -> None:
    """Run an already quoted DDL statement without SQLAlchemy bind parsing.

    The runtime password is PostgreSQL-quoted before it enters ALTER/CREATE ROLE,
    but values such as `p:x:word` contain `:word`, which `text()` would parse
    as a bind placeholder even inside a SQL literal. The driver API receives the
    statement verbatim; generated identifiers and literals stay quoted by the
    caller.
    """
    await connection.exec_driver_sql(statement)


_ADMIN_ROLE_QUERY = """
SELECT r.rolname,
       r.rolsuper,
       r.rolcreatedb,
       r.rolcreaterole,
       has_schema_privilege(r.rolname, 'public', 'CREATE'),
       has_database_privilege(r.rolname, current_database(), 'CREATE'),
       EXISTS (SELECT 1 FROM pg_database d
                WHERE d.datname = current_database() AND d.datdba = r.oid),
       EXISTS (SELECT 1 FROM pg_namespace s
                WHERE s.nspname = 'public' AND s.nspowner = r.oid),
       EXISTS (SELECT 1 FROM pg_class c
                 JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relowner = r.oid
                  AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f'))
  FROM pg_roles r
 WHERE r.rolname = :role
"""

# Read only roleid/member: PostgreSQL 15 has no inherit_option/set_option
# columns on pg_auth_members (added in 16), and every membership in an
# administrative role is refused — including an ADMIN-only membership with
# INHERIT FALSE, SET FALSE, which can grant itself SET ROLE.
_ADMIN_MEMBERSHIP_QUERY = """
WITH RECURSIVE reachable(roleid) AS (
    SELECT oid FROM pg_roles WHERE rolname = :role
    UNION
    SELECT m.roleid
      FROM pg_auth_members AS m
      JOIN reachable AS r ON m.member = r.roleid
)
SELECT r.rolname,
       r.rolsuper,
       r.rolcreatedb,
       r.rolcreaterole,
       has_schema_privilege(r.rolname, 'public', 'CREATE'),
       has_database_privilege(r.rolname, current_database(), 'CREATE'),
       EXISTS (SELECT 1 FROM pg_database d
                WHERE d.datname = current_database() AND d.datdba = r.oid),
       EXISTS (SELECT 1 FROM pg_namespace s
                WHERE s.nspname = 'public' AND s.nspowner = r.oid),
       EXISTS (SELECT 1 FROM pg_class c
                 JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relowner = r.oid
                  AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f'))
  FROM pg_roles r
 WHERE r.rolname <> :role
   AND r.oid IN (SELECT roleid FROM reachable)
 ORDER BY r.rolname
"""


def _describe_admin_privileges(row: Any) -> list[str]:
    (
        _name,
        is_superuser,
        can_createdb,
        can_createrole,
        schema_create,
        database_create,
        owns_database,
        owns_public_schema,
        owns_public_objects,
    ) = row
    findings: list[str] = []
    if is_superuser:
        findings.append("superuser")
    if can_createdb:
        findings.append("CREATEDB")
    if can_createrole:
        findings.append("CREATEROLE")
    if schema_create:
        findings.append("CREATE on schema public")
    if database_create:
        findings.append("CREATE on database")
    if owns_database:
        findings.append("owner of database")
    if owns_public_schema:
        findings.append("owner of schema public")
    if owns_public_objects:
        findings.append("owner of public objects")
    return findings


async def _administrative_memberships(connection: AsyncConnection, role: str) -> list[str]:
    """Administrative roles the runtime identity is a member of."""
    rows = (await connection.execute(text(_ADMIN_MEMBERSHIP_QUERY), {"role": role})).fetchall()
    findings: list[str] = []
    for row in rows:
        name = str(row[0])
        flags = _describe_admin_privileges(row)
        if flags:
            findings.append(f"member of privileged role {name!r} ({', '.join(flags)})")
    return findings


async def _administrative_privileges(connection: AsyncConnection, role: str) -> list[str] | None:
    """Direct and assumable administrative privileges, or None if role is absent."""
    row = (await connection.execute(text(_ADMIN_ROLE_QUERY), {"role": role})).one_or_none()
    if row is None:
        return None
    findings = _describe_admin_privileges(row)
    findings.extend(await _administrative_memberships(connection, role))
    return findings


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
    role = await connection.scalar(text("SELECT current_user"))
    privileged = (
        await _administrative_privileges(connection, str(role)) if role is not None else None
    )
    if privileged is None:
        raise DatabaseNotReady("could not read the runtime role from pg_roles")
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
    if exists:
        memberships = await _administrative_memberships(connection, runtime_role)
        if memberships:
            raise RoleProvisioningRefused(
                f"runtime role {runtime_role!r} has administrative role memberships "
                f"({'; '.join(memberships)}); revoke them or choose a dedicated login"
            )
    role_sql = await _quote_ident(connection, runtime_role)
    password_sql = await _quote_literal(connection, password)
    attributes = f"LOGIN PASSWORD {password_sql} NOSUPERUSER NOCREATEDB NOCREATEROLE"
    statement = (
        f"ALTER ROLE {role_sql} {attributes}" if exists else f"CREATE ROLE {role_sql} {attributes}"
    )
    try:
        await _exec_ddl(connection, statement)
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
            await _exec_ddl(connection, template.format(**quoted))
        relations = (
            await connection.execute(
                text(
                    """
SELECT format('%I.%I', n.nspname, c.relname)
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'public'
   AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
   AND NOT (c.relkind = 'r' AND c.relname = 'alembic_version')
 ORDER BY c.relname
"""
                )
            )
        ).fetchall()
        for (relation,) in relations:
            await _exec_ddl(
                connection,
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {relation} TO {quoted['runtime']}",
            )
        if await connection.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_tables"
                " WHERE schemaname = 'public' AND tablename = 'alembic_version')"
            )
        ):
            await _exec_ddl(
                connection,
                f"GRANT SELECT ON TABLE {quoted['schema']}.alembic_version TO {quoted['runtime']}",
            )
    except SQLAlchemyError as exc:
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        reason = _server_error_message(exc)
        raise RoleProvisioningRefused(
            f"could not grant runtime privileges to {runtime_role!r}"
            f" (SQLSTATE {sqlstate or type(exc).__name__}: {reason})"
        ) from None


async def _reassign_public_application_objects(
    connection: AsyncConnection, *, former_oid: int, owner_sql: str
) -> int:
    """Move the current database's public application objects to the owner.

    Used instead of REASSIGN OWNED for the initdb bootstrap superuser: that role
    owns the system catalogs and schemas PostgreSQL refuses to reassign. Only
    application relations, routines, types and the public schema (when owned by
    the former role) in this database move; pg_catalog, information_schema,
    toast tables, extension members and shared objects keep their ownership.
    """
    transferred = 0
    owns_public_schema = await connection.scalar(
        text("SELECT nspowner = :former_oid FROM pg_namespace WHERE nspname = 'public'"),
        {"former_oid": former_oid},
    )
    if owns_public_schema:
        await _exec_ddl(connection, f"ALTER SCHEMA public OWNER TO {owner_sql}")
        transferred += 1
    relations = (
        await connection.execute(
            text(
                """
SELECT c.relkind::text, format('%I.%I', n.nspname, c.relname)
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'public'
   AND c.relowner = :former_oid
   AND c.relkind IN ('r', 'p', 'S', 'v', 'm', 'f')
   AND NOT EXISTS (
       SELECT 1 FROM pg_depend d
        WHERE d.classid = 'pg_class'::regclass
          AND d.objid = c.oid
          AND d.deptype = 'e'
   )
 ORDER BY CASE c.relkind
            WHEN 'r' THEN 1 WHEN 'p' THEN 1 WHEN 'S' THEN 2
            WHEN 'v' THEN 3 WHEN 'm' THEN 4 ELSE 5 END,
          c.relname
"""
            ),
            {"former_oid": former_oid},
        )
    ).fetchall()
    relation_keywords = {
        "r": "TABLE",
        "p": "TABLE",
        "S": "SEQUENCE",
        "v": "VIEW",
        "m": "MATERIALIZED VIEW",
        "f": "FOREIGN TABLE",
    }
    for relkind, qualified in relations:
        keyword = relation_keywords[str(relkind)]
        await _exec_ddl(connection, f"ALTER {keyword} {qualified} OWNER TO {owner_sql}")
        transferred += 1
    routines = (
        await connection.execute(
            text(
                """
SELECT p.prokind::text,
       format('%I.%I(%s)', n.nspname, p.proname,
              pg_get_function_identity_arguments(p.oid))
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE n.nspname = 'public'
   AND p.proowner = :former_oid
   AND NOT EXISTS (
       SELECT 1 FROM pg_depend d
        WHERE d.classid = 'pg_proc'::regclass
          AND d.objid = p.oid
          AND d.deptype = 'e'
   )
 ORDER BY p.proname, p.oid
"""
            ),
            {"former_oid": former_oid},
        )
    ).fetchall()
    routine_keywords = {"a": "AGGREGATE", "p": "PROCEDURE"}
    for prokind, signature in routines:
        keyword = routine_keywords.get(str(prokind), "FUNCTION")
        await _exec_ddl(connection, f"ALTER {keyword} {signature} OWNER TO {owner_sql}")
        transferred += 1
    types = (
        await connection.execute(
            text(
                """
SELECT format('%I.%I', n.nspname, t.typname)
  FROM pg_type t
  JOIN pg_namespace n ON n.oid = t.typnamespace
 WHERE n.nspname = 'public'
   AND t.typowner = :former_oid
   AND t.typcategory <> 'A'
   AND (t.typrelid = 0
        OR EXISTS (SELECT 1 FROM pg_class c
                    WHERE c.oid = t.typrelid AND c.relkind = 'c'))
   AND NOT EXISTS (
       SELECT 1 FROM pg_depend d
        WHERE d.classid = 'pg_type'::regclass
          AND d.objid = t.oid
          AND d.deptype = 'e'
   )
 ORDER BY t.typname
"""
            ),
            {"former_oid": former_oid},
        )
    ).fetchall()
    for (qualified,) in types:
        await _exec_ddl(connection, f"ALTER TYPE {qualified} OWNER TO {owner_sql}")
        transferred += 1
    return transferred


async def reassign_owned_objects(
    connection: AsyncConnection,
    *,
    former_role: str,
    privileged_role: str,
) -> bool:
    """Hand objects owned by a distinct former role to the privileged owner."""
    if former_role.casefold() == privileged_role.casefold():
        return False
    former_oid = await connection.scalar(
        text("SELECT oid FROM pg_roles WHERE rolname = :role"), {"role": former_role}
    )
    if former_oid is None:
        logger.info("former role %s not found; nothing to reassign", former_role)
        return False
    former_sql = await _quote_ident(connection, former_role)
    owner_sql = await _quote_ident(connection, privileged_role)
    try:
        if int(former_oid) == _BOOTSTRAP_SUPERUSER_OID:
            transferred = await _reassign_public_application_objects(
                connection, former_oid=int(former_oid), owner_sql=owner_sql
            )
            logger.info(
                "bootstrap former role %s: transferred %d public application object(s) to %s;"
                " system ownership left unchanged",
                former_role,
                transferred,
                privileged_role,
            )
        else:
            await _exec_ddl(connection, f"REASSIGN OWNED BY {former_sql} TO {owner_sql}")
    except SQLAlchemyError as exc:
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        reason = _server_error_message(exc)
        raise RoleProvisioningRefused(
            f"could not reassign objects owned by {former_role!r} to {privileged_role!r}"
            f" (SQLSTATE {sqlstate or type(exc).__name__}: {reason})"
        ) from None
    return True


async def _retirement_runtime_role(
    runtime_url: str, former_role: str, config: Config | None
) -> str:
    runtime_engine = create_async_engine(runtime_url, hide_parameters=True)
    try:
        try:
            async with runtime_engine.connect() as connection:
                await require_supported_server(connection)
                await connection.execute(text("SELECT 1"))
                await _require_head(connection, config)
                return str(await connection.scalar(text("SELECT current_user")))
        except MigrationRefused as exc:
            raise RuntimeConnectionRefused(f"runtime database probe refused: {exc}") from None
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


async def retire_former_role(
    *,
    privileged_url: str,
    runtime_url: str,
    former_role: str,
    config: Config | None = None,
) -> None:
    """Set a former role to NOLOGIN after checking both connections are on PostgreSQL 19.

    The runtime must also answer ``SELECT 1`` at the migration head. A
    failed probe leaves the former role untouched. Roll back with the
    documented ``ALTER ROLE <role> LOGIN PASSWORD '<retained former password>'``.
    """
    _validate_identifier(former_role, "the former role")
    lock_engine = create_async_engine(
        privileged_url, isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    try:
        async with lock_engine.connect() as connection:
            await require_supported_server(connection)
            runtime_role = await _retirement_runtime_role(runtime_url, former_role, config)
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
                await _exec_ddl(connection, f"ALTER ROLE {role_sql} NOLOGIN")
            finally:
                with suppress(Exception):
                    await connection.execute(
                        text("SELECT pg_advisory_unlock(hashtext('narrare_migrations'))")
                    )
    finally:
        await lock_engine.dispose()
    logger.info("retired former role %s (NOLOGIN)", former_role)
