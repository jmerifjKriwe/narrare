"""The schema's two test/development helpers, held equal by one gate.

``init_schema`` is the privileged test/dev helper: the three extensions, then
the history — replayed on a fresh database, bootstrap-stamped onto a
models-built one (design D4), upgraded in place on a versioned one — so an
upgrade can reach a database that already exists, which ``create_all`` never
could. Production never starts from here: the app only verifies the head and
schema setup runs through ``python -m app.kernel.db.migrate`` with its own
privileged URL. ``reset_schema`` is the tests' path: drop everything and build
from the models, so what a test sees is exactly what the models say. The gate
in ``app/kernel/db/tests/test_migrations.py`` — an empty database replayed to
head equals the models — is what keeps the two paths identical (design D12),
not discipline.

``just db-init`` runs the migration command with an explicit privileged
development URL; ``just db-reset`` throws the database away and re-runs it.
"""

from sqlalchemy import bindparam, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db.base import Base
from app.kernel.db.migrate import prepare_database, register_models
from app.kernel.db.revisions import (
    REQUIRED_EXTENSIONS,
    MigrationRefused,
    extension_refusal,
    missing_extensions,
)
from app.kernel.db.testsupport import (
    admin_name_lock,
    drop_schema_objects,
    require_owned_name,
    require_unattached,
    verify_registered_target,
)


async def init_schema(database_url: str) -> None:
    """Bring a database to the history's head; idempotent on every Narrare state.

    A fresh database is replayed from nothing, a models-built one is
    bootstrap-stamped once its schema equals the models', a versioned one is
    upgraded in place — ``prepare_database`` decides, and refuses by name
    anything else. The pre-migration dump is the migration command's concern
    (design D5), and ``just db-init`` runs that command for a development
    database: one behind head takes the same pre-upgrade dump, under the same
    default — ``NARRE_MIGRATION_BACKUP``, a dump when revisions are pending
    and tables exist. A suite that must not dump sets
    ``NARRE_MIGRATION_BACKUP=skip`` (the API conftest does).
    """
    await prepare_database(database_url)


async def reset_schema(database_url: str) -> None:
    """Drop and recreate every table the models define.

    The test suites run this against their own databases, so what the tests
    see is exactly what the models say — there is no older schema to drift
    from. Tests keep the models path (D12): replaying the history per
    conftest would be slower, and the gate proves the paths equal anyway.
    """
    require_unattached("reset_schema")
    name = make_url(database_url).database or ""
    require_owned_name(name, "reset_schema")
    engine = create_async_engine(database_url)
    try:
        async with admin_name_lock(name, server_url=database_url), engine.begin() as connection:
            await verify_registered_target(connection, name, "reset_schema")
            # The one drop-everything (app/kernel/db/testsupport.py): tables
            # the current models no longer know must go too, and dependent
            # views with them. The target connection is the verified one.
            await drop_schema_objects(connection)
            offered = {
                extension_name
                for (extension_name,) in await connection.execute(
                    text(
                        "SELECT name FROM pg_available_extensions WHERE name IN :names"
                    ).bindparams(bindparam("names", expanding=True)),
                    {"names": list(REQUIRED_EXTENSIONS)},
                )
            }
            if missing := missing_extensions(offered):
                raise MigrationRefused(extension_refusal(missing))
            for extension in REQUIRED_EXTENSIONS:
                # nosemgrep
                await connection.execute(text(f"CREATE EXTENSION IF NOT EXISTS {extension}"))
            # The models, not the history: tests create their schema from
            # the models — registered by the one seam, kernel and capability
            # modules both, not by whichever imports this module's callers
            # happened to make.
            register_models()
            await connection.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    # Never promote the runtime URL to a privileged migration connection: the
    # old module entry point delegates to the privileged migration command.
    from app.kernel.db.migrate import main

    raise SystemExit(main())
