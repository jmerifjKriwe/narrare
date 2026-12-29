"""The migration history's read side, the schema writer, and the migration command.

The read side: which revision is head, and whether a database's schema still
equals the models'. The write side: ``prepare_database`` takes a database from
wherever it is to the history's head — replaying a fresh one, bootstrap-
stamping a models-built one, upgrading a versioned one — under the advisory
lock that serialises two concurrent starts, with a restorable dump taken
first while revisions are pending and the database holds tables — a fresh
first boot takes none, which keeps pg_dump out of its requirements
(design D5) — and refuses, by name, every
state it does not understand (design D4 to D7 of the schema-migrations
design). ``ensure_extensions`` is the write side's pre-step (D7) and lives
here because ``prepare_database`` is its caller. The gates in
``app/kernel/db/tests/test_migrations.py`` pin all of it.

``python -m app.kernel.db.migrate`` is the privileged command (Befund 21):
it reads ``NARRE_MIGRATION_DATABASE_URL`` only (no runtime fallback),
provisions the unprivileged runtime role from ``NARRE_DB_USER`` /
``NARRE_DB_PASSWORD``, applies exact grants and default privileges, reassigns
objects from an optional distinct ``NARRE_FORMER_DB_USER``, takes the
pre-migration dump, upgrades Alembic, re-grants and checks the head. The
``retire --former <role>`` subcommand proves the runtime connection and head
before setting the former role to NOLOGIN; the documented rollback is
``ALTER ROLE <role> LOGIN PASSWORD '<retained former password>'``.

The comparison's table set: ``register_models`` imports every model module
for its registration side effect — ``env.py``, ``reset_schema`` and the
comparisons call it, so no caller's import graph is a hidden precondition.
The bootstrap compares an unversioned database against the *baseline*
revision's replayed schema (reflected from a per-target scratch database on
the same server), then against the models at head, and stamps whichever it
matches — the baseline or head (CodeRabbit round 1 and its fix, 2026-11-01);
the equality gate compares against the models' metadata.
"""

import argparse
import asyncio
import logging
import sys
from os import environ
from typing import TYPE_CHECKING

from alembic import command
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.kernel.db.backup import BackupFailed
from app.kernel.db.bootstrap import (  # pyright: ignore[reportPrivateUsage]  # re-exported for tests
    _scratch_database_name,  # pyright: ignore[reportPrivateUsage]  # re-exported for tests
    _sidecar_url,  # pyright: ignore[reportPrivateUsage]  # re-exported for tests
    current_revision,
    prepare_database,
)
from app.kernel.db.catalog import catalog_diffs, diff_against_models
from app.kernel.db.revisions import (
    ALEMBIC_INI,
    DUPLICATE_CATALOG,
    INSUFFICIENT_PRIVILEGE,
    MAX_SERVER_MAJOR,
    REQUIRED_EXTENSIONS,
    REQUIRED_SERVER_MAJOR,
    UNDEFINED_TABLE,
    MigrationOutcome,
    MigrationRefused,
    baseline_revision,
    default_config,
    ensure_extensions,
    extension_refusal,
    head_revision,
    missing_extensions,
    register_models,
    server_refusal,
    supports_server,
)
from app.kernel.db.roles import (
    DatabaseNotReady,
    MigrationSettings,
    PrivilegedRuntimeRole,
    RoleProvisioningRefused,
    RuntimeConnectionRefused,
    grant_runtime_privileges,
    provision_runtime_role,
    reassign_owned_objects,
    resolve_migration_settings,
    retire_former_role,
    verify_database_ready,
)
from app.kernel.db.url import (
    DatabaseConfigurationError,
    MigrationConfigurationError,
    resolve,
    resolve_migration_url,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from pathlib import Path

    from alembic.config import Config

logger = logging.getLogger(__name__)

__all__ = [
    "ALEMBIC_INI",
    "DUPLICATE_CATALOG",
    "INSUFFICIENT_PRIVILEGE",
    "MAX_SERVER_MAJOR",
    "REQUIRED_EXTENSIONS",
    "REQUIRED_SERVER_MAJOR",
    "UNDEFINED_TABLE",
    "DatabaseNotReady",
    "MigrationConfigurationError",
    "MigrationOutcome",
    "MigrationRefused",
    "MigrationSettings",
    "PrivilegedRuntimeRole",
    "RoleProvisioningRefused",
    "RuntimeConnectionRefused",
    "_scratch_database_name",
    "_sidecar_url",
    "baseline_revision",
    "catalog_diffs",
    "command",
    "current_revision",
    "default_config",
    "diff_against_models",
    "ensure_extensions",
    "extension_refusal",
    "head_revision",
    "main",
    "migrate_database",
    "missing_extensions",
    "prepare_database",
    "register_models",
    "resolve_migration_settings",
    "server_refusal",
    "supports_server",
    "verify_database_ready",
]


async def migrate_database(
    settings: MigrationSettings,
    *,
    config: Config | None = None,
    backup: bool = True,
    backup_dir: Path | None = None,
) -> MigrationOutcome:
    """Run the full privileged migration command for one database.

    Inside ``prepare_database``'s advisory lock the order is: extensions,
    runtime role provisioning, grants and default privileges, optional
    REASSIGN OWNED, pre-migration dump, Alembic upgrade, re-grant, head check.
    """
    url = settings.migration_url.render_as_string(hide_password=False)

    async def _run(step: Callable[[AsyncConnection], Awaitable[object]]) -> None:
        engine = create_async_engine(url, hide_parameters=True)
        try:
            async with engine.begin() as connection:
                await step(connection)
        finally:
            await engine.dispose()

    async def _before_migration() -> None:
        async def apply(connection: AsyncConnection) -> None:
            await provision_runtime_role(
                connection,
                privileged_role=settings.privileged_role,
                runtime_role=settings.runtime_role,
                password=settings.runtime_password,
            )
            await grant_runtime_privileges(
                connection,
                database=settings.database,
                privileged_role=settings.privileged_role,
                runtime_role=settings.runtime_role,
            )
            if settings.former_role is not None:
                await reassign_owned_objects(
                    connection,
                    former_role=settings.former_role,
                    privileged_role=settings.privileged_role,
                )

        await _run(apply)

    async def _after_upgrade() -> None:
        async def apply(connection: AsyncConnection) -> None:
            await grant_runtime_privileges(
                connection,
                database=settings.database,
                privileged_role=settings.privileged_role,
                runtime_role=settings.runtime_role,
            )

        await _run(apply)

    outcome = await prepare_database(
        url,
        backup=backup,
        backup_dir=backup_dir,
        config=config,
        before_migration=_before_migration,
        after_upgrade=_after_upgrade,
    )
    logger.info(
        "database %s migrated %s -> %s; runtime role %s ready",
        settings.database,
        outcome.from_revision,
        outcome.to_revision,
        settings.runtime_role,
    )
    return outcome


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.kernel.db.migrate",
        description=(
            "Provision the runtime role, apply exact grants, migrate the database "
            "and verify its head using NARRE_MIGRATION_DATABASE_URL only."
        ),
        epilog=(
            "Retire rollback: ALTER ROLE <role> LOGIN PASSWORD '<retained former "
            "password>'; run it with the privileged connection before any further step."
        ),
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("migrate", help="migrate the database (the default)")
    retire = subparsers.add_parser(
        "retire", help="set a former runtime role to NOLOGIN after a PostgreSQL 19 runtime probe"
    )
    retire.add_argument("--former", required=True, help="former runtime role to retire")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> int:
    """The ``python -m app.kernel.db.migrate`` entry point; returns an exit code."""
    args = _parser().parse_args(list(argv) if argv is not None else None)
    source: Mapping[str, str] = environ if env is None else env
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.command == "retire":
            runtime_url = resolve(source).url.render_as_string(hide_password=False)
            migration_url = resolve_migration_url(source).render_as_string(hide_password=False)
            asyncio.run(
                retire_former_role(
                    privileged_url=migration_url,
                    runtime_url=runtime_url,
                    former_role=args.former,
                )
            )
            print(f"retired former role {args.former} (NOLOGIN)")
        else:
            settings = resolve_migration_settings(source)
            outcome = asyncio.run(migrate_database(settings))
            print(
                f"database {settings.database} at {outcome.to_revision}; "
                f"runtime role {settings.runtime_role} ready"
            )
    except (
        MigrationConfigurationError,
        MigrationRefused,
        BackupFailed,
        DatabaseNotReady,
        PrivilegedRuntimeRole,
        DatabaseConfigurationError,
        SQLAlchemyError,
    ) as exc:
        print(f"migration refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
