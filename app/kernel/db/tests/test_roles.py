"""Real PostgreSQL role, grant, migration and retirement gates.

Every test here drives a throwaway database and roles on the real test server;
nothing is mocked. The privileged connection is the server's administration
role only for its own isolated database and roles; the runtime role is always a
separate, unprivileged login.
"""

import asyncio
import logging
import os
import shutil
import subprocess
import traceback
from contextlib import asynccontextmanager
from secrets import token_hex
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote
from uuid import uuid4

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport
from app.kernel.db.backup import backup_command, backup_environment, dump_database
from app.kernel.db.base import Base
from app.kernel.db.migrate import MigrationRefused, main, migrate_database
from app.kernel.db.revisions import (
    default_config,
    ensure_extensions,
    head_revision,
    register_models,
    server_refusal,
)
from app.kernel.db.roles import (
    DatabaseNotReady,
    PrivilegedRuntimeRole,
    RoleProvisioningRefused,
    RuntimeConnectionRefused,
    _server_error_message,  # pyright: ignore[reportPrivateUsage]
    grant_runtime_privileges,
    provision_runtime_role,
    reassign_owned_objects,
    resolve_migration_settings,
    retire_former_role,
    verify_database_ready,
)
from app.kernel.db.url import MigrationConfigurationError, resolve_migration_url

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterator, Mapping
    from pathlib import Path

    from sqlalchemy.engine import URL


@pytest.fixture(autouse=True)
def _restore_database_url() -> Iterator[None]:
    """Put NARRE_DATABASE_URL back if prepare_database aimed alembic at a test db."""
    previous = os.environ.get("NARRE_DATABASE_URL")
    yield
    if previous is None:
        os.environ.pop("NARRE_DATABASE_URL", None)
    else:
        os.environ["NARRE_DATABASE_URL"] = previous


def _role_name(prefix: str) -> str:
    return f"nr_{prefix}_{token_hex(4)}"


def _with_credentials(url: URL | str, *, user: str, password: str | None) -> str:
    parsed = make_url(str(url)).set(username=user, password=password)
    return parsed.render_as_string(hide_password=False)


async def _server_execute(
    statement: str, params: dict[str, Any] | None = None, *, database: str = "postgres"
) -> None:
    engine = create_async_engine(
        testsupport.admin_url(database), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text(statement), params or {})
    finally:
        await engine.dispose()


async def _scalar(url: str, statement: str, params: dict[str, Any] | None = None) -> Any:
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(text(statement), params or {})
    finally:
        await engine.dispose()


async def _rows(url: str, statement: str, params: dict[str, Any] | None = None) -> list[Any]:
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            return list((await connection.execute(text(statement), params or {})).fetchall())
    finally:
        await engine.dispose()


async def _create_role(
    name: str,
    *,
    password: str,
    login: bool = True,
    superuser: bool = False,
    createdb: bool = False,
    createrole: bool = False,
) -> str:
    engine = create_async_engine(
        testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    try:
        async with engine.connect() as connection:
            literal = await connection.scalar(
                text("SELECT quote_literal(:password)"), {"password": password}
            )
            attributes = " ".join(
                (
                    "LOGIN" if login else "NOLOGIN",
                    f"PASSWORD {literal}",
                    "SUPERUSER" if superuser else "NOSUPERUSER",
                    "CREATEDB" if createdb else "NOCREATEDB",
                    "CREATEROLE" if createrole else "NOCREATEROLE",
                )
            )
            await connection.execute(text(f'CREATE ROLE "{name}" {attributes}'))
    finally:
        await engine.dispose()
    return name


async def _drop_role(name: str) -> None:
    await _server_execute(f'DROP ROLE IF EXISTS "{name}"')


async def _can_connect(url: str) -> bool:
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(text("SELECT 1")) == 1
    except Exception:
        return False
    finally:
        await engine.dispose()


async def _role_can_login(role: str) -> bool:
    value = await _scalar(
        testsupport.admin_url("postgres"),
        "SELECT rolcanlogin FROM pg_roles WHERE rolname = :role",
        {"role": role},
    )
    return bool(value)


@asynccontextmanager
async def _isolated_database(
    *, owner: str | None = None, prefix: str = "roles"
) -> AsyncGenerator[tuple[str, str]]:
    name = testsupport.test_database(f"{prefix}_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, name)
    if owner is not None:
        await _server_execute(f'ALTER DATABASE "{name}" OWNER TO "{owner}"')
    try:
        yield name, testsupport.url_for(name)
    finally:
        await asyncio.to_thread(testsupport.drop_database, name)


def _migration_env(
    database_url: str, runtime: str, password: str, *, former: str | None = None
) -> dict[str, str]:
    env = {
        "NARRE_MIGRATION_DATABASE_URL": database_url,
        "NARRE_DB_USER": runtime,
        "NARRE_DB_PASSWORD": password,
    }
    if former is not None:
        env["NARRE_FORMER_DB_USER"] = former
    return env


GUARD_RUN = "0123456789abcdef0123456789abcdef"
GUARD_UTC = "20261228T120000000000Z"
GUARD_PREFIX = "narrare-pg19-upgrade "


async def _set_database_marker(database: str, marker: str | None) -> None:
    value = "NULL" if marker is None else "'" + marker.replace("'", "''") + "'"
    await _server_execute(f'COMMENT ON DATABASE "{database}" IS {value}', database=database)


async def _alter_role_password(role: str, password: str) -> None:
    engine = create_async_engine(
        testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    try:
        async with engine.connect() as connection:
            literal = await connection.scalar(
                text("SELECT quote_literal(:password)"), {"password": password}
            )
            await connection.execute(text(f'ALTER ROLE "{role}" LOGIN PASSWORD {literal}'))
    finally:
        await engine.dispose()


async def test_fresh_installation_provisions_runtime_role_and_exact_grants() -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"rt-{token_hex(6)}"
    try:
        async with _isolated_database() as (_database, database_url):
            roles.append(runtime)
            outcome = await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, password)),
                backup=False,
            )
            assert outcome.to_revision == head_revision()
            assert await _scalar(database_url, "SELECT version_num FROM alembic_version") == (
                head_revision()
            )
            assert await _rows(
                database_url,
                "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole"
                " FROM pg_roles WHERE rolname = :role",
                {"role": runtime},
            ) == [(True, False, False, False)]
            assert (
                await _scalar(
                    database_url,
                    "SELECT count(*) FROM pg_extension"
                    " WHERE extname IN ('vector', 'pg_trgm', 'unaccent')",
                )
                == 3
            )

            # Objects created later by the privileged owner inherit the default
            # privileges: DML on tables, USAGE/SELECT on sequences, EXECUTE on
            # functions.
            await _server_execute(
                "CREATE TABLE role_probe (id serial primary key, value text)", database=_database
            )
            await _server_execute(
                "CREATE FUNCTION role_probe_fn() RETURNS integer LANGUAGE sql AS 'SELECT 42'",
                database=_database,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=password)
            engine = create_async_engine(runtime_url, hide_parameters=True)
            try:
                async with engine.begin() as connection:
                    inserted = await connection.scalar(
                        text("INSERT INTO role_probe (value) VALUES ('first') RETURNING id")
                    )
                    assert inserted == 1
                    await connection.execute(
                        text("UPDATE role_probe SET value = 'changed' WHERE id = 1")
                    )
                    assert (
                        await connection.scalar(text("SELECT value FROM role_probe WHERE id = 1"))
                        == "changed"
                    )
                    assert await connection.scalar(text("SELECT role_probe_fn()")) == 42
                    assert await connection.scalar(text("SELECT count(*) FROM users")) == 0
                    await connection.execute(text("DELETE FROM role_probe WHERE id = 1"))
            finally:
                await engine.dispose()

            await verify_database_ready(
                runtime_url, env={"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"}
            )
    finally:
        for role in roles:
            await _drop_role(role)


async def test_runtime_role_lacks_administrative_privileges() -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"rt-{token_hex(6)}"
    try:
        async with _isolated_database() as (_database, database_url):
            roles.append(runtime)
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, password)),
                backup=False,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=password)
            engine = create_async_engine(
                runtime_url, isolation_level="AUTOCOMMIT", hide_parameters=True
            )
            try:
                for statement in (
                    "CREATE TABLE public.runtime_forbidden (id integer)",
                    "CREATE SCHEMA runtime_forbidden_schema",
                    "CREATE ROLE runtime_forbidden_role",
                    "CREATE DATABASE runtime_forbidden_db",
                    "CREATE EXTENSION hstore",
                    "TRUNCATE users",
                ):
                    with pytest.raises(ProgrammingError) as failed:
                        async with engine.connect() as connection:
                            await connection.execute(text(statement))
                    assert getattr(failed.value.__cause__, "sqlstate", None) == "42501", statement
            finally:
                await engine.dispose()
    finally:
        for role in roles:
            await _drop_role(role)


async def test_prepared_server_reuses_extensions_and_updates_existing_runtime_role() -> None:
    roles: list[str] = []
    runtime = _role_name("prep")
    old_password = f"old-{token_hex(6)}"
    new_password = f"new-{token_hex(6)}"
    try:
        await _create_role(
            runtime,
            password=old_password,
            createdb=True,
            createrole=True,
        )
        roles.append(runtime)
        async with _isolated_database() as (_database, database_url):
            await ensure_extensions(database_url)
            outcome = await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, new_password)),
                backup=False,
            )
            assert outcome.to_revision == head_revision()
            assert await _rows(
                database_url,
                "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole"
                " FROM pg_roles WHERE rolname = :role",
                {"role": runtime},
            ) == [(True, False, False, False)]
            assert not await _can_connect(
                _with_credentials(database_url, user=runtime, password=old_password)
            )
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=new_password)
            )
    finally:
        for role in roles:
            await _drop_role(role)


async def test_existing_volume_reassigns_owned_objects_and_preserves_data() -> None:
    roles: list[str] = []
    former = _role_name("former")
    former_password = f"former-{token_hex(6)}"
    runtime = _role_name("app")
    runtime_password = f"rt-{token_hex(6)}"
    try:
        await _create_role(former, password=former_password)
        roles.append(former)
        async with _isolated_database(owner=former, prefix="roles_volume") as (
            _database,
            database_url,
        ):
            admin_role = make_url(database_url).username
            assert admin_role is not None
            await ensure_extensions(database_url)
            register_models()
            former_url = _with_credentials(database_url, user=former, password=former_password)
            user_id = uuid4()
            former_engine = create_async_engine(former_url, hide_parameters=True)
            try:
                async with former_engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                    await connection.execute(
                        text(
                            "INSERT INTO users (id, email, created_at) VALUES (:id, :email, now())"
                        ),
                        {"id": user_id, "email": "former@example.test"},
                    )
            finally:
                await former_engine.dispose()
            assert (
                await _scalar(
                    database_url,
                    "SELECT tableowner FROM pg_tables"
                    " WHERE schemaname = 'public' AND tablename = 'users'",
                )
                == former
            )

            roles.append(runtime)
            env = _migration_env(database_url, runtime, runtime_password, former=former)
            outcome = await migrate_database(resolve_migration_settings(env), backup=False)
            assert outcome.to_revision == head_revision()
            table_owners = await _rows(
                database_url,
                "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public'",
            )
            assert table_owners
            assert all(owner == admin_role for _table, owner in table_owners), table_owners
            assert (
                await _scalar(
                    database_url,
                    "SELECT count(*) FROM pg_sequences"
                    " WHERE schemaname = 'public' AND sequenceowner = :former",
                    {"former": former},
                )
                == 0
            )
            assert (
                await _scalar(
                    database_url,
                    "SELECT email FROM users WHERE id = :id",
                    {"id": user_id},
                )
                == "former@example.test"
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)
            runtime_engine = create_async_engine(runtime_url, hide_parameters=True)
            try:
                async with runtime_engine.begin() as connection:
                    assert (
                        await connection.scalar(
                            text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
                        )
                        == "former@example.test"
                    )
                    await connection.execute(
                        text("UPDATE users SET email = :email WHERE id = :id"),
                        {"email": "runtime@example.test", "id": user_id},
                    )
            finally:
                await runtime_engine.dispose()
            assert await _can_connect(former_url)  # not retired by the upgrade

            # Idempotent: a second run keeps head and ownership.
            second = await migrate_database(resolve_migration_settings(env), backup=False)
            assert second.from_revision == head_revision()
            assert second.to_revision == head_revision()
            assert (
                await _scalar(
                    database_url,
                    "SELECT email FROM users WHERE id = :id",
                    {"id": user_id},
                )
                == "runtime@example.test"
            )
    finally:
        for role in roles:
            await _drop_role(role)


async def test_runtime_password_with_colon_tokens_survives_create_and_rotation() -> None:
    """A PostgreSQL-quoted password such as p:x:word is never parsed as a bind token."""
    roles: list[str] = []
    runtime = _role_name("colon")
    first_password = "p:x:word"
    second_password = "a:bc"
    try:
        async with _isolated_database(prefix="roles_colon") as (_database, database_url):
            roles.append(runtime)
            env = _migration_env(database_url, runtime, first_password)
            outcome = await migrate_database(resolve_migration_settings(env), backup=False)
            assert outcome.to_revision == head_revision()
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=first_password)
            )
            rotated = await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, second_password)),
                backup=False,
            )
            assert rotated.to_revision == head_revision()
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=second_password)
            )
            assert not await _can_connect(
                _with_credentials(database_url, user=runtime, password=first_password)
            )
            await verify_database_ready(
                _with_credentials(database_url, user=runtime, password=second_password),
                env={"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"},
            )
    finally:
        for role in roles:
            await _drop_role(role)


def test_admin_membership_query_has_no_postgresql_16_only_columns() -> None:
    """The recursive query reads only roleid/member so PostgreSQL 15 works too."""
    from app.kernel.db.roles import _ADMIN_MEMBERSHIP_QUERY  # pyright: ignore[reportPrivateUsage]

    assert "pg_auth_members" in _ADMIN_MEMBERSHIP_QUERY
    assert "m.roleid" in _ADMIN_MEMBERSHIP_QUERY
    assert "m.member" in _ADMIN_MEMBERSHIP_QUERY
    for column in ("admin_option", "inherit_option", "set_option"):
        assert column not in _ADMIN_MEMBERSHIP_QUERY


async def test_runtime_role_with_non_inherited_admin_membership_is_refused() -> None:
    """A membership in the privileged owner is admin even without INHERIT."""
    roles: list[str] = []
    runtime = _role_name("member_app")
    owner = _role_name("owner")
    owner_password = f"owner-{token_hex(6)}"
    runtime_password = f"rt-{token_hex(6)}"
    try:
        roles.append(runtime)
        roles.append(owner)
        await _create_role(owner, password=owner_password, superuser=True)
        async with _isolated_database(prefix="roles_membership") as (
            _database,
            database_url,
        ):
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, runtime_password)),
                backup=False,
            )
            await _server_execute(
                f'GRANT "{owner}" TO "{runtime}" WITH INHERIT FALSE, SET TRUE',
                database=_database,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)
            engine = create_async_engine(
                runtime_url, isolation_level="AUTOCOMMIT", hide_parameters=True
            )
            try:
                async with engine.connect() as connection:
                    await connection.execute(text(f'SET ROLE "{owner}"'))
                    assert await connection.scalar(text("SELECT current_user")) == owner
                    await connection.execute(text("RESET ROLE"))
            finally:
                await engine.dispose()

            with pytest.raises(PrivilegedRuntimeRole) as verify_refused:
                await verify_database_ready(
                    runtime_url, env={"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"}
                )
            assert owner in str(verify_refused.value)
            assert "member of privileged role" in str(verify_refused.value)

            with pytest.raises(RoleProvisioningRefused) as provision_refused:
                await migrate_database(
                    resolve_migration_settings(
                        _migration_env(database_url, runtime, runtime_password)
                    ),
                    backup=False,
                )
            assert owner in str(provision_refused.value)
            assert "administrative role memberships" in str(provision_refused.value)
    finally:
        for role in roles:
            await _drop_role(role)


async def test_runtime_role_with_admin_only_membership_is_refused() -> None:
    """ADMIN-only membership (INHERIT FALSE, SET FALSE) is refused too.

    Such a membership cannot SET ROLE directly, but PostgreSQL 16+ lets the
    member grant itself SET ROLE (or INHERIT) on the role, so any membership
    in an administrative role is administrative regardless of its options.
    """
    roles: list[str] = []
    runtime = _role_name("admin_only_app")
    owner = _role_name("owner")
    owner_password = f"owner-{token_hex(6)}"
    runtime_password = f"rt-{token_hex(6)}"
    try:
        roles.append(runtime)
        roles.append(owner)
        await _create_role(owner, password=owner_password)
        async with _isolated_database(prefix="roles_admin_membership", owner=owner) as (
            _database,
            database_url,
        ):
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, runtime_password)),
                backup=False,
            )
            await _server_execute(
                f'GRANT "{owner}" TO "{runtime}" WITH ADMIN TRUE, INHERIT FALSE, SET FALSE',
                database=_database,
            )
            options = await _rows(
                testsupport.admin_url(_database),
                "SELECT m.admin_option, m.inherit_option, m.set_option"
                " FROM pg_auth_members AS m"
                " JOIN pg_roles AS granted ON granted.oid = m.roleid"
                " JOIN pg_roles AS member ON member.oid = m.member"
                " WHERE granted.rolname = :owner AND member.rolname = :runtime",
                {"owner": owner, "runtime": runtime},
            )
            assert options == [(True, False, False)]

            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)
            with pytest.raises(PrivilegedRuntimeRole) as verify_refused:
                await verify_database_ready(
                    runtime_url, env={"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"}
                )
            message = str(verify_refused.value)
            assert owner in message
            assert "member of privileged role" in message

            with pytest.raises(RoleProvisioningRefused) as provision_refused:
                await migrate_database(
                    resolve_migration_settings(
                        _migration_env(database_url, runtime, runtime_password)
                    ),
                    backup=False,
                )
            assert owner in str(provision_refused.value)
            assert "administrative role memberships" in str(provision_refused.value)
    finally:
        for role in roles:
            await _drop_role(role)


async def test_bootstrap_superuser_former_role_reassigns_application_objects_only() -> None:
    """Upgrade from POSTGRES_USER=former (initdb OID 10) preserves system ownership."""
    roles: list[str] = []
    admin_role = make_url(testsupport.admin_url("postgres")).username
    assert admin_role is not None
    admin_oid = await _scalar(
        testsupport.admin_url("postgres"),
        "SELECT oid FROM pg_roles WHERE rolname = :role",
        {"role": admin_role},
    )
    assert admin_oid == 10, "the test server's admin role must be initdb's bootstrap superuser"
    privileged = _role_name("migrator")
    privileged_password = f"mig-{token_hex(6)}"
    runtime = _role_name("app")
    runtime_password = f"rt-{token_hex(6)}"
    try:
        await _create_role(privileged, password=privileged_password, superuser=True)
        roles.append(privileged)
        roles.append(runtime)
        async with _isolated_database(prefix="roles_bootstrap") as (
            database,
            database_url,
        ):
            await _server_execute(
                "CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)",
                database=database,
            )
            await _server_execute(
                "INSERT INTO alembic_version (version_num) VALUES (:head)",
                {"head": head_revision()},
                database=database,
            )
            await _server_execute(
                "CREATE TABLE bootstrap_probe (id serial PRIMARY KEY, value text)",
                database=database,
            )
            await _server_execute(
                "INSERT INTO bootstrap_probe (value) VALUES ('legacy')", database=database
            )
            await _server_execute("CREATE SEQUENCE bootstrap_extra_seq", database=database)
            await _server_execute(
                "CREATE VIEW bootstrap_probe_view AS SELECT value FROM bootstrap_probe",
                database=database,
            )
            await _server_execute(
                "CREATE MATERIALIZED VIEW bootstrap_probe_matview AS"
                " SELECT value FROM bootstrap_probe",
                database=database,
            )
            await _server_execute(
                "CREATE FUNCTION bootstrap_probe_fn() RETURNS integer LANGUAGE sql AS 'SELECT 42'",
                database=database,
            )
            await _server_execute(
                "CREATE TYPE bootstrap_probe_enum AS ENUM ('one', 'two')",
                database=database,
            )
            await _server_execute(
                "CREATE TYPE bootstrap_probe_composite AS (a integer, b text)",
                database=database,
            )
            await ensure_extensions(database_url)

            privileged_url = _with_credentials(
                database_url, user=privileged, password=privileged_password
            )
            env = _migration_env(privileged_url, runtime, runtime_password, former=admin_role)
            outcome = await migrate_database(resolve_migration_settings(env), backup=False)
            assert outcome.to_revision == head_revision()

            public_relations = await _rows(
                database_url,
                "SELECT c.relname, c.relowner::regrole::text, c.relkind"
                " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'public'"
                " AND c.relkind IN ('r', 'p', 'S', 'v', 'm')"
                " ORDER BY c.relname",
            )
            assert public_relations
            for _name, owner, _kind in public_relations:
                assert owner == privileged, public_relations
            public_routines = await _rows(
                database_url,
                "SELECT p.proname, p.proowner::regrole::text"
                " FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname = 'public' AND p.proname LIKE 'bootstrap_probe%'",
            )
            assert public_routines == [("bootstrap_probe_fn", privileged)]
            public_types = await _rows(
                database_url,
                "SELECT t.typname, t.typowner::regrole::text"
                " FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace"
                " WHERE n.nspname = 'public' AND t.typname LIKE 'bootstrap_probe%'"
                " AND t.typcategory <> 'A' AND t.typtype IN ('e', 'd', 'c')"
                " AND (t.typrelid = 0 OR EXISTS (SELECT 1 FROM pg_class c"
                "   WHERE c.oid = t.typrelid AND c.relkind = 'c'))"
                " ORDER BY t.typname",
            )
            assert public_types == [
                ("bootstrap_probe_composite", privileged),
                ("bootstrap_probe_enum", privileged),
            ]
            # System schemas, catalogs and shared database ownership stay with
            # the bootstrap role; only public application objects moved.
            assert await _rows(
                database_url,
                "SELECT nspname, nspowner::regrole::text FROM pg_namespace"
                " WHERE nspname IN ('pg_catalog', 'information_schema')"
                " ORDER BY nspname",
            ) == [("information_schema", admin_role), ("pg_catalog", admin_role)]
            assert (
                await _scalar(
                    database_url,
                    "SELECT count(*) FROM pg_class c"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = 'pg_catalog' AND c.relowner <> :admin",
                    {"admin": admin_oid},
                )
                == 0
            )
            assert (
                await _scalar(
                    database_url,
                    "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = :db",
                    {"db": database},
                )
                == admin_role
            )
            assert (
                await _scalar(
                    database_url,
                    "SELECT value FROM bootstrap_probe WHERE id = 1",
                )
                == "legacy"
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)
            assert await _scalar(runtime_url, "SELECT value FROM bootstrap_probe_view") == "legacy"
            await verify_database_ready(
                runtime_url, env={"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"}
            )
    finally:
        for role in roles:
            await _drop_role(role)


async def test_runtime_role_cannot_rewrite_migration_history() -> None:
    """alembic_version is read-only to the runtime; application tables keep DML."""
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"rt-{token_hex(6)}"
    try:
        async with _isolated_database(prefix="roles_history_guard") as (
            _database,
            database_url,
        ):
            roles.append(runtime)
            env = _migration_env(database_url, runtime, password)
            await migrate_database(resolve_migration_settings(env), backup=False)
            runtime_url = _with_credentials(database_url, user=runtime, password=password)
            engine = create_async_engine(
                runtime_url, isolation_level="AUTOCOMMIT", hide_parameters=True
            )
            try:
                async with engine.connect() as connection:
                    assert (
                        await connection.scalar(text("SELECT version_num FROM alembic_version"))
                        == head_revision()
                    )
                for statement in (
                    "UPDATE alembic_version SET version_num = 'forged'",
                    "INSERT INTO alembic_version (version_num) VALUES ('forged')",
                    "DELETE FROM alembic_version",
                ):
                    with pytest.raises(ProgrammingError) as refused:
                        async with engine.connect() as connection:
                            await connection.execute(text(statement))
                    assert getattr(refused.value.__cause__, "sqlstate", None) == "42501", statement
            finally:
                await engine.dispose()
            await verify_database_ready(
                runtime_url, env={"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"}
            )

            # Re-running the migration (rotation) keeps the version guard.
            await migrate_database(resolve_migration_settings(env), backup=False)
            engine = create_async_engine(
                runtime_url, isolation_level="AUTOCOMMIT", hide_parameters=True
            )
            try:
                with pytest.raises(ProgrammingError) as refused:
                    async with engine.connect() as connection:
                        await connection.execute(
                            text("UPDATE alembic_version SET version_num = 'forged'")
                        )
                assert getattr(refused.value.__cause__, "sqlstate", None) == "42501"
                async with engine.connect() as connection:
                    await connection.execute(
                        text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                        {"id": uuid4()},
                    )
            finally:
                await engine.dispose()
    finally:
        for role in roles:
            await _drop_role(role)


async def test_password_rotation_with_rollback_and_no_secret_in_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    first_password = f"first-{token_hex(6)}"
    second_password = f"second-{token_hex(6)}"
    caplog.set_level(logging.INFO)
    try:
        async with _isolated_database(prefix="roles_rotation") as (_database, database_url):
            roles.append(runtime)
            env = _migration_env(database_url, runtime, first_password)
            await migrate_database(resolve_migration_settings(env), backup=False)
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=first_password)
            )
            assert not await _can_connect(
                _with_credentials(database_url, user=runtime, password=second_password)
            )

            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, second_password)),
                backup=False,
            )
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=second_password)
            )
            assert not await _can_connect(
                _with_credentials(database_url, user=runtime, password=first_password)
            )
            assert await _scalar(database_url, "SELECT version_num FROM alembic_version") == (
                head_revision()
            )

            # Documented rollback: keep the old password and put it back before
            # any further step.
            await _alter_role_password(runtime, first_password)
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=first_password)
            )
            assert not await _can_connect(
                _with_credentials(database_url, user=runtime, password=second_password)
            )
    finally:
        for role in roles:
            await _drop_role(role)
    assert first_password not in caplog.text
    assert second_password not in caplog.text


async def test_retire_only_after_runtime_probe_and_documented_rollback() -> None:
    roles: list[str] = []
    former = _role_name("former")
    former_password = f"former-{token_hex(6)}"
    runtime = _role_name("app")
    runtime_password = f"rt-{token_hex(6)}"
    try:
        await _create_role(former, password=former_password)
        roles.append(former)
        async with _isolated_database(prefix="roles_retire") as (_database, database_url):
            roles.append(runtime)
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, runtime_password)),
                backup=False,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)
            former_url = _with_credentials(database_url, user=former, password=former_password)
            assert await _can_connect(former_url)

            # Wrong runtime credentials: the probe fails, the former role stays.
            with pytest.raises(RuntimeConnectionRefused):
                await retire_former_role(
                    privileged_url=database_url,
                    runtime_url=_with_credentials(
                        database_url, user=runtime, password="wrong-password"
                    ),
                    former_role=former,
                )
            assert await _role_can_login(former)
            assert await _can_connect(former_url)

            # Behind head: the probe fails too.
            head = head_revision()
            revision = ScriptDirectory.from_config(default_config()).get_revision(head)
            assert revision is not None
            previous = revision.down_revision
            if isinstance(previous, tuple):
                previous = previous[0]
            assert previous is not None
            await _server_execute(
                "UPDATE alembic_version SET version_num = :previous",
                {"previous": previous},
                database=_database,
            )
            with pytest.raises(DatabaseNotReady):
                await retire_former_role(
                    privileged_url=database_url,
                    runtime_url=runtime_url,
                    former_role=former,
                )
            assert await _role_can_login(former)
            await _server_execute(
                "UPDATE alembic_version SET version_num = :head",
                {"head": head},
                database=_database,
            )

            await retire_former_role(
                privileged_url=database_url,
                runtime_url=runtime_url,
                former_role=former,
            )
            assert not await _role_can_login(former)
            assert not await _can_connect(former_url)

            # Documented rollback: restore LOGIN and the retained password before
            # any further step.
            await _alter_role_password(former, former_password)
            assert await _role_can_login(former)
            assert await _can_connect(former_url)

            # Retiring the active runtime or the privileged role is refused.
            with pytest.raises(RoleProvisioningRefused):
                await retire_former_role(
                    privileged_url=database_url,
                    runtime_url=runtime_url,
                    former_role=runtime,
                )
            privileged_role = make_url(database_url).username
            assert privileged_role is not None
            with pytest.raises(RoleProvisioningRefused):
                await retire_former_role(
                    privileged_url=database_url,
                    runtime_url=runtime_url,
                    former_role=privileged_role,
                )

            # A former role that does not exist is refused by name.
            missing = _role_name("missing")
            with pytest.raises(RoleProvisioningRefused, match="does not exist"):
                await retire_former_role(
                    privileged_url=database_url,
                    runtime_url=runtime_url,
                    former_role=missing,
                )
    finally:
        for role in roles:
            await _drop_role(role)


async def test_retire_refuses_marker_states_without_changing_the_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roles: list[str] = []
    former = _role_name("former")
    former_password = f"former-{token_hex(6)}"
    runtime = _role_name("app")
    runtime_password = f"rt-{token_hex(6)}"
    monkeypatch.delenv("NARRE_MIGRATION_VERIFY", raising=False)
    try:
        await _create_role(former, password=former_password)
        roles.append(former)
        async with _isolated_database(prefix="roles_retire_guard") as (
            database,
            database_url,
        ):
            roles.append(runtime)
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, runtime_password)),
                backup=False,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)
            markers = {
                f"promoted {GUARD_RUN} {GUARD_UTC}": "awaits its decision",
                f"returned {GUARD_RUN} {GUARD_UTC}": "kept for recovery only",
                f"stale {GUARD_RUN} {GUARD_UTC}": "changed after its dump",
                f"scratch {GUARD_RUN}": "open migration",
                f"restored {GUARD_RUN}": "open migration",
                f"previous {GUARD_RUN}": "open migration",
                f"abandoned {GUARD_RUN} {GUARD_UTC}": "open migration",
                f"discarded {GUARD_RUN} {GUARD_UTC}": "open migration",
                f"migrating {GUARD_RUN} {GUARD_UTC}": "open migration",
                f"migrated {GUARD_RUN} a→b": "open migration",
            }
            try:
                for marker, expected in markers.items():
                    await _set_database_marker(database, GUARD_PREFIX + marker)
                    try:
                        with pytest.raises(MigrationRefused) as refused:
                            await retire_former_role(
                                privileged_url=database_url,
                                runtime_url=runtime_url,
                                former_role=former,
                            )
                        assert expected in str(refused.value)
                        assert await _role_can_login(former)
                    finally:
                        await _set_database_marker(database, None)
                # A matching verification run ID does not make the migration
                # entry point's retire allowed on a promoted database.
                await _set_database_marker(
                    database, GUARD_PREFIX + f"promoted {GUARD_RUN} {GUARD_UTC}"
                )
                monkeypatch.setenv("NARRE_MIGRATION_VERIFY", GUARD_RUN)
                with pytest.raises(MigrationRefused, match="awaits its decision"):
                    await retire_former_role(
                        privileged_url=database_url,
                        runtime_url=runtime_url,
                        former_role=former,
                    )
                assert await _role_can_login(former)
            finally:
                await _set_database_marker(database, None)
    finally:
        for role in roles:
            await _drop_role(role)


def test_retire_cli_refuses_promoted_database_without_changing_role(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    former = _role_name("former")
    runtime_password = f"rt-{token_hex(6)}"
    former_password = f"former-{token_hex(6)}"
    database_name = testsupport.test_database(f"roles_cli_retire_{token_hex(3)}")
    try:
        testsupport.ensure_database(database_name)
        asyncio.run(_create_role(former, password=former_password))
        roles.append(former)
        database_url = testsupport.url_for(database_name)
        env = {
            "NARRE_MIGRATION_DATABASE_URL": database_url,
            "NARRE_DB_USER": runtime,
            "NARRE_DB_PASSWORD": runtime_password,
            "NARRE_BACKUP_DIR": str(tmp_path / "backups"),
            "NARRE_MIGRATION_BACKUP": "skip",
            "NARRE_DATABASE_URL": _with_credentials(
                database_url, user=former, password=former_password
            ),
        }
        assert main(["migrate"], env=env) == 0
        roles.append(runtime)
        capsys.readouterr()
        asyncio.run(
            _set_database_marker(database_name, GUARD_PREFIX + f"promoted {GUARD_RUN} {GUARD_UTC}")
        )
        env["NARRE_DATABASE_URL"] = _with_credentials(
            database_url, user=runtime, password=runtime_password
        )
        assert main(["retire", "--former", former], env=env) == 1
        captured = capsys.readouterr()
        assert "migration refused" in captured.err
        assert "awaits its decision" in captured.err
        assert runtime_password not in captured.out + captured.err
        assert former_password not in captured.out + captured.err
        assert asyncio.run(_role_can_login(former))
    finally:
        asyncio.run(_set_database_marker(database_name, None))
        testsupport.drop_database(database_name)
        for role in roles:
            asyncio.run(_drop_role(role))


async def test_retire_runs_the_server_guard_before_changing_the_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roles: list[str] = []
    former = _role_name("former")
    former_password = f"former-{token_hex(6)}"
    runtime = _role_name("app")
    runtime_password = f"rt-{token_hex(6)}"
    try:
        await _create_role(former, password=former_password)
        roles.append(former)
        async with _isolated_database(prefix="roles_retire_server") as (
            _database,
            database_url,
        ):
            roles.append(runtime)
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, runtime_password)),
                backup=False,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=runtime_password)

            async def _server_refused(_connection: object) -> None:
                raise MigrationRefused(server_refusal(170006))

            monkeypatch.setattr("app.kernel.db.roles.require_supported_server", _server_refused)

            with pytest.raises(MigrationRefused) as refused:
                await retire_former_role(
                    privileged_url=database_url,
                    runtime_url=runtime_url,
                    former_role=former,
                )
            assert "PostgreSQL 19" in str(refused.value)
            assert "17" in str(refused.value)
            assert await _role_can_login(former)
    finally:
        for role in roles:
            await _drop_role(role)


async def test_verify_database_ready_strict_role_check() -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"rt-{token_hex(6)}"
    createdb_role = _role_name("createdb")
    createrole_role = _role_name("createrole")
    try:
        async with _isolated_database(prefix="roles_strict") as (_database, database_url):
            roles.append(runtime)
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, password)),
                backup=False,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=password)
            strict = {"NARRE_REQUIRE_UNPRIVILEGED_RUNTIME": "1"}
            await verify_database_ready(runtime_url, env=strict)

            # Superuser runtime refused, naming the role and the privilege.
            with pytest.raises(PrivilegedRuntimeRole) as refused:
                await verify_database_ready(database_url, env=strict)
            assert "superuser" in str(refused.value).lower()

            # CREATEDB and CREATEROLE roles with only the read access the head
            # check needs are refused before the app starts.
            async with _isolated_database(prefix="roles_strict_extra") as (
                extra_database,
                extra_url,
            ):
                await migrate_database(
                    resolve_migration_settings(_migration_env(extra_url, runtime, password)),
                    backup=False,
                )
                for role, flag in ((createdb_role, "createdb"), (createrole_role, "createrole")):
                    role_password = f"flag-{token_hex(6)}"
                    await _create_role(
                        role,
                        password=role_password,
                        createdb=flag == "createdb",
                        createrole=flag == "createrole",
                    )
                    roles.append(role)
                    role_url = _with_credentials(extra_url, user=role, password=role_password)
                    await _server_execute(
                        f'GRANT SELECT ON TABLE alembic_version TO "{role}"',
                        database=extra_database,
                    )
                    with pytest.raises(PrivilegedRuntimeRole) as refused:
                        await verify_database_ready(role_url, env=strict)
                    assert flag in str(refused.value).lower()
                    await _server_execute(
                        f'REVOKE ALL PRIVILEGES ON TABLE alembic_version FROM "{role}"',
                        database=extra_database,
                    )
                    await _drop_role(role)
                    roles.remove(role)

            # Schema CREATE refused as privileged even without superuser flags.
            await _server_execute(
                f'GRANT CREATE ON SCHEMA public TO "{runtime}"', database=_database
            )
            try:
                with pytest.raises(PrivilegedRuntimeRole) as refused:
                    await verify_database_ready(runtime_url, env=strict)
                assert "schema" in str(refused.value).lower()
            finally:
                await _server_execute(
                    f'REVOKE CREATE ON SCHEMA public FROM "{runtime}"',
                    database=_database,
                )
            await verify_database_ready(runtime_url, env=strict)
    finally:
        for role in roles:
            await _drop_role(role)


async def test_dump_and_restore_with_roles_keeps_password_out_of_argv_and_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"p@ss:w/rd#{token_hex(4)}"
    caplog.set_level(logging.INFO)
    try:
        async with _isolated_database(prefix="roles_dump") as (source_database, database_url):
            roles.append(runtime)
            await migrate_database(
                resolve_migration_settings(_migration_env(database_url, runtime, password)),
                backup=False,
            )
            await _server_execute(
                "CREATE TABLE role_probe (id serial primary key, value text)",
                database=source_database,
            )
            runtime_url = _with_credentials(database_url, user=runtime, password=password)
            runtime_engine = create_async_engine(runtime_url, hide_parameters=True)
            try:
                async with runtime_engine.begin() as connection:
                    await connection.execute(text("INSERT INTO role_probe (value) VALUES ('seed')"))
            finally:
                await runtime_engine.dispose()

            calls: list[tuple[list[str], dict[str, str]]] = []
            real_run = subprocess.run

            def recording_run(
                command_line: Any, *args: Any, **kwargs: Any
            ) -> subprocess.CompletedProcess[bytes]:
                env = cast("Mapping[str, str]", kwargs.get("env") or {})
                calls.append(
                    (
                        [str(part) for part in command_line],
                        {str(k): str(v) for k, v in env.items()},
                    )
                )
                return cast(
                    "subprocess.CompletedProcess[bytes]",
                    real_run(command_line, *args, **kwargs),
                )

            monkeypatch.setattr(subprocess, "run", recording_run)
            dumps = tmp_path / "dumps"
            dump = await dump_database(runtime_url, dumps)
            assert dump.read_bytes()[:5] == b"PGDMP"
            assert calls
            encoded_password = quote(password, safe="")
            for argv, call_env in calls:
                joined = " ".join(argv)
                assert password not in joined
                assert encoded_password not in joined
                assert call_env.get("PGPASSWORD") == password
            assert password not in caplog.text

            # Restore into a fresh database as the privileged role with the
            # password only in PGPASSWORD; the restored data and runtime ACLs
            # both survive.
            async with _isolated_database(prefix="roles_restore") as (
                _target_database,
                target_url,
            ):
                parsed = make_url(target_url)
                target_no_password = (
                    parsed._replace(password=None)  # pyright: ignore[reportPrivateUsage]
                    .render_as_string(hide_password=False)
                    .replace("+asyncpg", "")
                )
                pg_restore = shutil.which("pg_restore")
                assert pg_restore is not None
                restore = subprocess.run(  # noqa: S603  fixed argv, resolved tool
                    [
                        pg_restore,
                        "--no-owner",
                        "--dbname",
                        target_no_password,
                        str(dump),
                    ],
                    capture_output=True,
                    check=False,
                    env={**os.environ, "PGPASSWORD": parsed.password or ""},
                )
                assert restore.returncode == 0, restore.stderr.decode(errors="replace")
                assert (
                    await _scalar(target_url, "SELECT version_num FROM alembic_version")
                    == head_revision()
                )
                assert (
                    await _scalar(target_url, "SELECT value FROM role_probe WHERE id = 1") == "seed"
                )
                restored_runtime_url = _with_credentials(
                    target_url, user=runtime, password=password
                )
                assert (
                    await _scalar(restored_runtime_url, "SELECT value FROM role_probe WHERE id = 1")
                    == "seed"
                )
    finally:
        for role in roles:
            await _drop_role(role)


def test_backup_command_and_environment_keep_password_out_of_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    password = "p@ss:secret/42"
    url = _with_credentials(
        "postgresql+asyncpg://u:old@h:5432/db?ssl=require", user="u", password=password
    )
    monkeypatch.delenv("NARRE_BACKUP_COMMAND", raising=False)
    command_line = backup_command(url, tmp_path / "dump.dump")
    assert password not in " ".join(command_line)
    assert "%40" not in " ".join(command_line)
    assert command_line[-1] == "postgresql://u@h:5432/db?sslmode=require"
    assert backup_environment(url)["PGPASSWORD"] == password

    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "pg_dump --format=custom --file {file} {url}")
    template_command = backup_command(url, tmp_path / "dump.dump")
    assert password not in " ".join(template_command)
    assert template_command[-1] == "postgresql://u@h:5432/db?sslmode=require"


def test_migration_settings_require_a_password_and_hide_it_in_repr_and_str() -> None:
    marker = f"rt-secret-{token_hex(6)}"
    env = {
        "NARRE_MIGRATION_DATABASE_URL": "postgresql+asyncpg://priv:priv-secret@h:5432/db",
        "NARRE_DB_USER": "runtime",
        "NARRE_DB_PASSWORD": marker,
    }
    settings = resolve_migration_settings(env)
    assert settings.runtime_password == marker
    for rendered in (repr(settings), str(settings)):
        assert marker not in rendered
        assert "priv-secret" not in rendered
    for empty in ("", "   "):
        with pytest.raises(MigrationConfigurationError) as refused:
            resolve_migration_settings({**env, "NARRE_DB_PASSWORD": empty})
        message = str(refused.value)
        assert "NARRE_DB_PASSWORD" in message
        assert marker not in message
    with pytest.raises(MigrationConfigurationError) as missing_role:
        resolve_migration_settings({**env, "NARRE_DB_USER": ""})
    assert "NARRE_DB_USER" in str(missing_role.value)
    assert marker not in str(missing_role.value)


def test_server_error_message_redacts_secrets_and_truncates_long_messages() -> None:
    secret = f"rt-secret-{token_hex(6)}"
    redacted = _server_error_message(
        RuntimeError(f'permission denied for role with secret "{secret}"'), secrets=(secret,)
    )
    assert secret not in redacted
    assert "[redacted]" in redacted
    assert redacted == 'permission denied for role with secret "[redacted]"'

    long_message = "x" * 300
    truncated = _server_error_message(RuntimeError(long_message))
    assert len(truncated) == 240
    assert truncated == "x" * 237 + "..."
    assert long_message not in truncated


async def test_verify_database_ready_refuses_invalid_version_history() -> None:
    async with _isolated_database(prefix="roles_history") as (database, database_url):
        await _server_execute(
            "CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)",
            database=database,
        )
        await _server_execute(
            "INSERT INTO alembic_version (version_num) VALUES ('rev-one'), ('rev-two')",
            database=database,
        )
        with pytest.raises(DatabaseNotReady) as refused:
            await verify_database_ready(database_url)
        message = str(refused.value)
        assert "holds 2 revisions" in message
        assert "rev-one" in message
        assert "rev-two" in message


async def test_privileged_role_without_createrole_refuses_without_leaking_password(
    caplog: pytest.LogCaptureFixture,
) -> None:
    roles: list[str] = []
    limited = _role_name("limited")
    limited_password = f"lim-{token_hex(6)}"
    new_runtime = _role_name("new")
    existing_runtime = _role_name("existing")
    marker = f"rt:p:x:secret-{token_hex(6)}"
    caplog.set_level(logging.INFO)
    try:
        await _create_role(limited, password=limited_password)
        roles.append(limited)
        await _create_role(existing_runtime, password=f"old-{token_hex(6)}")
        roles.append(existing_runtime)
        async with _isolated_database(prefix="roles_createrole") as (_database, database_url):
            limited_url = _with_credentials(database_url, user=limited, password=limited_password)
            engine = create_async_engine(limited_url, hide_parameters=True)
            try:
                for target in (new_runtime, existing_runtime):
                    with pytest.raises(RoleProvisioningRefused) as refused:
                        async with engine.begin() as connection:
                            await provision_runtime_role(
                                connection,
                                privileged_role=limited,
                                runtime_role=target,
                                password=marker,
                            )
                    message = str(refused.value)
                    assert "SQLSTATE 42501" in message
                    assert "permission denied" in message.lower()
                    assert marker not in message
                    assert marker not in repr(refused.value)
                    formatted = "".join(
                        traceback.format_exception(
                            type(refused.value), refused.value, refused.value.__traceback__
                        )
                    )
                    assert marker not in formatted
            finally:
                await engine.dispose()
            assert (
                await _scalar(
                    database_url,
                    "SELECT 1 FROM pg_roles WHERE rolname = :role",
                    {"role": new_runtime},
                )
                is None
            )
    finally:
        for role in roles:
            await _drop_role(role)
    assert marker not in caplog.text


async def test_grant_and_reassign_failures_name_the_server_message() -> None:
    roles: list[str] = []
    limited = _role_name("limited")
    limited_password = f"lim-{token_hex(6)}"
    runtime = _role_name("app")
    former = _role_name("former")
    try:
        await _create_role(limited, password=limited_password)
        roles.append(limited)
        await _create_role(runtime, password=f"rt-{token_hex(6)}")
        roles.append(runtime)
        await _create_role(former, password=f"former-{token_hex(6)}")
        roles.append(former)
        async with _isolated_database(prefix="roles_refuse") as (database, database_url):
            limited_url = _with_credentials(database_url, user=limited, password=limited_password)
            engine = create_async_engine(limited_url, hide_parameters=True)
            try:
                with pytest.raises(RoleProvisioningRefused) as grant_refused:
                    async with engine.begin() as connection:
                        await grant_runtime_privileges(
                            connection,
                            database=database,
                            privileged_role=former,
                            runtime_role=runtime,
                        )
                grant_message = str(grant_refused.value)
                assert "SQLSTATE" in grant_message
                assert "could not grant runtime privileges" in grant_message
                assert any(word in grant_message.lower() for word in ("permission", "owner")), (
                    grant_message
                )

                with pytest.raises(RoleProvisioningRefused) as reassign_refused:
                    async with engine.begin() as connection:
                        await reassign_owned_objects(
                            connection,
                            former_role=former,
                            privileged_role=limited,
                        )
                reassign_message = str(reassign_refused.value)
                assert "SQLSTATE" in reassign_message
                assert "could not reassign objects" in reassign_message
                assert any(word in reassign_message.lower() for word in ("permission", "member")), (
                    reassign_message
                )
            finally:
                await engine.dispose()
    finally:
        for role in roles:
            await _drop_role(role)


async def test_former_role_equal_to_privileged_role_skips_reassign(
    caplog: pytest.LogCaptureFixture,
) -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"rt-{token_hex(6)}"
    caplog.set_level(logging.INFO)
    try:
        async with _isolated_database(prefix="roles_same_former") as (_database, database_url):
            privileged_role = make_url(database_url).username
            assert privileged_role is not None
            roles.append(runtime)
            env = _migration_env(database_url, runtime, password, former=privileged_role.upper())
            outcome = await migrate_database(resolve_migration_settings(env), backup=False)
            assert outcome.to_revision == head_revision()
            assert await _role_can_login(privileged_role)
            assert "not found" not in caplog.text
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=password)
            )
    finally:
        for role in roles:
            await _drop_role(role)


async def test_missing_former_role_is_skipped_and_migration_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    password = f"rt-{token_hex(6)}"
    missing = _role_name("gone")
    caplog.set_level(logging.INFO)
    try:
        async with _isolated_database(prefix="roles_missing_former") as (
            _database,
            database_url,
        ):
            roles.append(runtime)
            env = _migration_env(database_url, runtime, password, former=missing)
            outcome = await migrate_database(resolve_migration_settings(env), backup=False)
            assert outcome.to_revision == head_revision()
            assert await _can_connect(
                _with_credentials(database_url, user=runtime, password=password)
            )
            assert (
                await _scalar(
                    database_url,
                    "SELECT 1 FROM pg_roles WHERE rolname = :role",
                    {"role": missing},
                )
                is None
            )
    finally:
        for role in roles:
            await _drop_role(role)
    assert f"former role {missing} not found" in caplog.text


def test_migration_configuration_refuses_without_fallback() -> None:
    runtime_only = {
        "NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@h:5432/db",
        "NARRE_DB_USER": "runtime",
        "NARRE_DB_PASSWORD": "secret",
    }
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url(runtime_only)
    assert "NARRE_MIGRATION_DATABASE_URL" in str(refused.value)
    with pytest.raises(MigrationConfigurationError) as settings_refused:
        resolve_migration_settings(runtime_only)
    assert "NARRE_MIGRATION_DATABASE_URL" in str(settings_refused.value)

    same_role = {
        **runtime_only,
        "NARRE_MIGRATION_DATABASE_URL": "postgresql+asyncpg://runtime:priv@h:5432/db",
        "NARRE_DB_USER": "runtime",
    }
    with pytest.raises(RoleProvisioningRefused) as refused_same:
        resolve_migration_settings(same_role)
    assert "runtime" in str(refused_same.value)


def test_cli_requires_migration_url_and_never_falls_back(
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = {
        "NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@h:5432/db",
        "NARRE_DB_USER": "runtime",
        "NARRE_DB_PASSWORD": "secret",
    }
    assert main([], env=env) == 1
    captured = capsys.readouterr()
    assert "NARRE_MIGRATION_DATABASE_URL" in captured.err
    assert "secret" not in captured.err
    assert "p@" not in captured.err


def test_cli_apply_and_retire_round_trip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    roles: list[str] = []
    runtime = _role_name("app")
    former = _role_name("former")
    runtime_password = f"rt-{token_hex(6)}"
    former_password = f"former-{token_hex(6)}"
    database_name = testsupport.test_database(f"roles_cli_{token_hex(3)}")
    try:
        testsupport.ensure_database(database_name)
        asyncio.run(_create_role(former, password=former_password))
        roles.append(former)
        database_url = testsupport.url_for(database_name)
        env = {
            "NARRE_MIGRATION_DATABASE_URL": database_url,
            "NARRE_DB_USER": runtime,
            "NARRE_DB_PASSWORD": runtime_password,
            "NARRE_BACKUP_DIR": str(tmp_path / "backups"),
            "NARRE_MIGRATION_BACKUP": "skip",
            "NARRE_DATABASE_URL": _with_credentials(
                database_url, user=former, password=former_password
            ),
        }
        assert main(["migrate"], env=env) == 0
        roles.append(runtime)
        out = capsys.readouterr()
        assert runtime_password not in out.out + out.err
        assert former_password not in out.out + out.err
        assert (
            asyncio.run(_scalar(database_url, "SELECT version_num FROM alembic_version"))
            == head_revision()
        )

        # Retire proves the (now runtime) schema connection, then disables the
        # former login.
        env["NARRE_DATABASE_URL"] = _with_credentials(
            database_url, user=runtime, password=runtime_password
        )
        assert main(["retire", "--former", former], env=env) == 0
        out = capsys.readouterr()
        assert runtime_password not in out.out + out.err
        assert former_password not in out.out + out.err
        assert not asyncio.run(_role_can_login(former))
    finally:
        testsupport.drop_database(database_name)
        for role in roles:
            asyncio.run(_drop_role(role))


def test_retire_unreachable_runtime_refuses_by_name_without_changing_role(
    capsys: pytest.CaptureFixture[str],
) -> None:
    roles: list[str] = []
    former = _role_name("former")
    former_password = f"former-{token_hex(6)}"
    runtime_password = f"runtime-secret-{token_hex(6)}"
    unavailable = f"postgresql+asyncpg://narrare_app:{runtime_password}@127.0.0.1:1/narrare"
    try:
        asyncio.run(_create_role(former, password=former_password))
        roles.append(former)

        with pytest.raises(RuntimeConnectionRefused) as refused:
            asyncio.run(
                retire_former_role(
                    privileged_url=testsupport.admin_url("postgres"),
                    runtime_url=unavailable,
                    former_role=former,
                )
            )
        rendered = "".join(
            traceback.format_exception(
                type(refused.value), refused.value, refused.value.__traceback__
            )
        )
        assert "runtime database probe" in str(refused.value)
        assert runtime_password not in str(refused.value)
        assert runtime_password not in rendered
        assert "ConnectionRefusedError" not in rendered
        assert asyncio.run(_role_can_login(former))

        env = {
            "NARRE_MIGRATION_DATABASE_URL": testsupport.admin_url("postgres"),
            "NARRE_DATABASE_URL": unavailable,
            "NARRE_DB_USER": "narrare_app",
            "NARRE_DB_PASSWORD": runtime_password,
        }
        assert main(["retire", "--former", former], env=env) == 1
        captured = capsys.readouterr()
        assert "migration refused" in captured.err
        assert "runtime database probe" in captured.err
        assert runtime_password not in captured.out + captured.err
        assert "Traceback" not in captured.out + captured.err
        assert asyncio.run(_role_can_login(former))
    finally:
        for role in roles:
            asyncio.run(_drop_role(role))
