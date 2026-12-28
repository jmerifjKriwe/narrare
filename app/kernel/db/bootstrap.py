"""Database preparation, split out of migrate.py: the write side that
takes a database to the history's head under the advisory lock, with a
restorable dump taken first while revisions are pending (design D4-D7).
"""

import asyncio
import hashlib
import logging
import os
import re
from contextlib import suppress
from os import environ
from pathlib import Path
from typing import TYPE_CHECKING, Any

from alembic import command
from alembic.config import Config  # noqa: TC002
from alembic.script import ScriptDirectory
from sqlalchemy import ForeignKeyConstraint, MetaData, UniqueConstraint, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.kernel.db.backup import BackupFailed, dump_database
from app.kernel.db.base import Base
from app.kernel.db.catalog import diff_against_models
from app.kernel.db.revisions import (
    DUPLICATE_CATALOG,
    INSUFFICIENT_PRIVILEGE,
    PG19_UPGRADE_MARKER_PREFIX,
    UNDEFINED_TABLE,
    MigrationOutcome,
    MigrationRefused,
    baseline_revision,
    default_config,
    ensure_extensions,
    head_revision,
    register_models,
    server_refusal,
    supports_server,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.engine import Connection
    from sqlalchemy.ext.asyncio import AsyncConnection

logger = logging.getLogger(__name__)


# The catalog behind the PK/FK normalization: every primary key ('p') and
# foreign key ('f') in the public schema, with its table, its column list
# and — for a foreign key — the referenced table.
_CONSTRAINT_CATALOG = text(
    """
    SELECT cl.relname AS table_name,
           c.conname AS constraint_name,
           c.contype::text AS kind,
           (SELECT array_agg(a.attname ORDER BY k.ord)
              FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord)
              JOIN pg_attribute AS a
                ON a.attrelid = c.conrelid AND a.attnum = k.attnum) AS columns,
           ref.relname AS referred_table
      FROM pg_constraint AS c
      JOIN pg_class AS cl ON cl.oid = c.conrelid
      JOIN pg_namespace AS n ON n.oid = cl.relnamespace
      LEFT JOIN pg_class AS ref ON ref.oid = c.confrelid
     WHERE n.nspname = 'public' AND c.contype IN ('p', 'f')
    """
)


async def current_revision(connection: AsyncConnection) -> str | None:
    """The revision the database's ``alembic_version`` row names; None if none.

    An absent version table means this database has no history yet, and that
    is ``None``. The catalog says so before the read, so the failing statement
    that would otherwise be logged by the server never runs. An existing table
    must name exactly one row.

    The read runs inside a savepoint: a table dropped between the catalog check
    and the read fails with 42P01, which rolls back to the savepoint and the
    connection stays usable — without the repair, every statement after the
    first read would die on an aborted transaction. Any other failure is a real
    problem and surfaces.

    Every row is read, not ``scalar``'s arbitrary one: two rows would mean
    two writers appointed two heads, and collapsing that to one revision
    hides the other — the database is refused instead.
    """
    if not await _has_version_table(connection):
        return None
    try:
        async with connection.begin_nested():
            rows = (
                await connection.execute(text("SELECT version_num FROM alembic_version"))
            ).fetchall()
    except ProgrammingError as exc:
        # The dialect's wrapped error carries the Postgres SQLSTATE.
        if getattr(exc.__cause__, "sqlstate", None) != UNDEFINED_TABLE:
            raise
        return None
    if len(rows) != 1:
        named = ", ".join(str(row[0]) for row in rows) or "none"
        raise MigrationRefused(
            f"alembic_version holds {len(rows)} revisions ({named}), expected exactly one"
        )
    return str(rows[0][0])


async def _has_version_table(connection: AsyncConnection) -> bool:
    """Whether the public schema holds the migration history's version table.

    ``current_revision``'s pre-check: a database that never migrated has no
    table, and asking the catalog answers that without a failing statement
    the server would log.
    """
    present: bool | None = await connection.scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename = 'alembic_version')"
        )
    )
    return bool(present)


async def _has_tables(connection: AsyncConnection) -> bool:
    """Whether the public schema holds any table.

    The bootstrap branch's trigger — tables without a history row are a
    candidate for the stamp — and the dump branch's gate (D5): the dump
    protects prose, and a database without tables has none.
    """
    present: bool | None = await connection.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public')")
    )
    return bool(present)


def legacy_data_version() -> str | None:
    """Only a successful, empty listing rules out legacy data on a configured mount."""
    path = environ.get("NARRE_LEGACY_PGDATA")
    if path is None:
        return None

    unreadable = "is present and not readable by this container"
    try:
        with os.scandir(path) as entries:
            if next(entries, None) is None:
                return None
    except FileNotFoundError as exc:
        raise MigrationRefused("is not mounted") from exc
    except OSError as exc:
        raise MigrationRefused(unreadable) from exc

    try:
        major = (Path(path) / "PG_VERSION").read_text(encoding="ascii").removesuffix("\n")
    except (OSError, UnicodeError) as exc:
        raise MigrationRefused(unreadable) from exc
    if not re.fullmatch(r"[0-9]{2}", major):
        raise MigrationRefused(unreadable)
    return major


async def _installation_guard(connection: AsyncConnection) -> None:
    path = environ.get("NARRE_LEGACY_PGDATA")
    if path is None:
        return

    declared = environ.get("NARRE_NEW_INSTALLATION") == "true"
    db = await connection.scalar(text("SELECT current_database()"))
    if await _has_tables(connection):
        if declared:
            raise MigrationRefused(
                f"NARRE_NEW_INSTALLATION is set, but the database {db} already holds tables: "
                "the declaration is only for an empty database. Remove it from .env and run "
                "docker compose up -d again, so the changed configuration is applied."
            )
        return

    guide = '"Moving an existing installation from PostgreSQL 17" in docs/user/install.md'
    try:
        major = legacy_data_version()
    except MigrationRefused as exc:
        detail = str(exc)
    else:
        if major is None:
            if declared:
                return
            raise MigrationRefused(
                f"the database {db} is empty and nothing declares this as a new installation, "
                f"so nothing was written. For existing data follow {guide}; for a new installation "
                'set NARRE_NEW_INSTALLATION=true in .env once, as "New installation" describes.'
            )
        detail = f"holds PostgreSQL {major}"

    raise MigrationRefused(
        f"the database {db} is empty and the legacy data volume at {path} (NARRE_LEGACY_PGDATA) "
        f"{detail}: starting here would create a new, empty instance beside the existing data, "
        f"so nothing was written. Follow {guide}."
    )


async def require_supported_server(connection: AsyncConnection) -> None:
    """Refuse a server that is not this release's PostgreSQL 19."""
    raw = await connection.scalar(text("SHOW server_version_num"))
    try:
        version_num = int(str(raw))
    except ValueError as exc:
        raise MigrationRefused(
            f"the server reported no usable server_version_num ({raw!r})"
        ) from exc
    if not supports_server(version_num):
        raise MigrationRefused(server_refusal(version_num))


async def promotion_marker(connection: AsyncConnection) -> str | None:
    """The PostgreSQL 19 migration marker on the current database, if any."""
    marker = await connection.scalar(
        text(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database"
            " WHERE datname = current_database()"
        )
    )
    if not isinstance(marker, str) or not marker.startswith(PG19_UPGRADE_MARKER_PREFIX):
        return None
    return marker


_OPEN_MARKER_STAGES = frozenset(
    {"scratch", "restored", "previous", "abandoned", "discarded", "migrated"}
)
_THREE_FIELD_STAGES = frozenset(
    {"migrating", "promoted", "released", "returned", "stale", "abandoned", "discarded", "migrated"}
)
_TWO_FIELD_STAGES = frozenset({"scratch", "restored", "previous"})
_KNOWN_MARKER_STAGES = _OPEN_MARKER_STAGES | {
    "migrating",
    "promoted",
    "released",
    "returned",
    "stale",
}


async def promotion_guard(connection: AsyncConnection, *, entry_point: str) -> None:
    marker = await promotion_marker(connection)
    if marker is None:
        return
    db = await connection.scalar(text("SELECT current_database()"))
    parts = marker.removeprefix(PG19_UPGRADE_MARKER_PREFIX).split()
    stage = parts[0] if parts else ""
    if stage in _THREE_FIELD_STAGES and len(parts) != 3:
        stage = ""
    if stage in _TWO_FIELD_STAGES and len(parts) != 2:
        stage = ""
    if not stage or stage not in _KNOWN_MARKER_STAGES:
        raise MigrationRefused(
            f"the database {db} holds an unrecognized migration marker ({marker}), so nothing "
            "was written. Inspect it with upgrade_postgres_17_to_19.sh status."
        )
    if stage in _OPEN_MARKER_STAGES:
        raise MigrationRefused(_open_migration_refusal(str(db), stage, parts[1]))
    if stage == "migrating":
        expected = environ.get("NARRE_MIGRATION_VERIFY")
        if entry_point == "migration" and expected == parts[1]:
            return
        raise MigrationRefused(_open_migration_refusal(str(db), stage, parts[1]))
    if stage == "promoted":
        expected = environ.get("NARRE_MIGRATION_VERIFY")
        if entry_point == "runtime" and expected == parts[1]:
            return
        raise MigrationRefused(
            f"the database {db} holds a migration that awaits its decision (promoted "
            f"{parts[1]}, not released), so the application is not started and nothing was "
            'written. Decide with release or return-to-17 as "Your decision" in '
            "docs/user/install.md describes."
        )
    if stage == "released":
        return
    if stage == "returned":
        raise MigrationRefused(
            f"the database {db} was returned to PostgreSQL 17 on {parts[2]} and is no instance "
            "to start: it is kept for recovery only. Start a new migration with "
            "upgrade_postgres_17_to_19.sh, or remove it yourself once nothing depends on it."
        )
    raise MigrationRefused(
        f"the database {db} holds a takeover whose source changed after its dump (stale "
        f"{parts[2]}), so it is not started. Run upgrade_postgres_17_to_19.sh again for a new "
        "migration."
    )


def _open_migration_refusal(db: str, stage: str, run: str) -> str:
    return (
        f"the database {db} belongs to an open migration ({stage} {run}), so it is not started "
        "and nothing was written. Continue or resolve it with upgrade_postgres_17_to_19.sh."
    )


async def runtime_startup_checks(database_url: str) -> None:
    """Check the server version and migration marker before the app serves."""
    engine = create_async_engine(database_url, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            await require_supported_server(connection)
            await promotion_guard(connection, entry_point="runtime")
    finally:
        await engine.dispose()


def _describe(diff: list[Any]) -> str:
    """A diff as one line a refusal can name: op, schema, table, column."""
    return "; ".join(" ".join(str(part) for part in op if part is not None) for op in diff)


async def _extensions_or_refuse(database_url: str) -> None:
    """``ensure_extensions``, with the one privilege failure as a refusal (D7)."""
    try:
        await ensure_extensions(database_url)
    except Exception as exc:
        # Only a privilege problem is the refusal the platform can act on
        # (D7): an unreachable host or a bad password is not a permissions
        # story, and surfaces unchanged.
        if getattr(exc.__cause__, "sqlstate", None) != INSUFFICIENT_PRIVILEGE:
            raise
        raise MigrationRefused(
            "could not create the extensions the schema's DDL needs "
            f"(vector, pg_trgm, unaccent): {exc}; on a hosted database the "
            "platform owns this step — have the extensions created, or grant "
            "this user the right to create extensions"
        ) from exc


async def _normalize_legacy_pk_fk_names(database_url: str) -> list[tuple[str, str, str]]:
    """Rename pre-convention PK and FK constraints to the convention's names.

    Postgres names what the pre-convention models left unnamed itself:
    ``<table>_pkey`` and ``<table>_<column>_fkey``. Alembic does not compare
    those two kinds, so they never refuse a bootstrap — but they stay
    non-canonical and bite the first revision that names them. Before the
    bootstrap's comparison, each such constraint whose convention name the
    models' metadata knows is renamed in place — both the old and the new
    name are derived, never hardcoded: the catalog yields the constraint's
    identity (table, columns, referenced table) and the legacy default it
    carries, the metadata yields the convention name for that same identity
    (CodeRabbit round 1, 2026-11-01).

    Idempotent by construction: a name already at its convention form, or
    anything that is not Postgres's legacy default, is left alone. The
    renames run in one transaction on their own connection — the caller has
    already taken the pre-migration dump (D5), so this write is covered.

    Returns the applied renames as ``(table, old, new)``; each is logged at
    INFO, one line naming the bootstrap normalization.
    """
    register_models()
    expected_pk: dict[str, str] = {}
    expected_fk: dict[tuple[str, tuple[str, ...], str], str] = {}
    for table in Base.metadata.tables.values():
        primary_key = table.primary_key
        # `name` is `str | _NoneName` — SQLAlchemy's unnamed sentinel mimics
        # None; only a rendered convention name counts here.
        if primary_key.columns and isinstance(primary_key.name, str):
            expected_pk[table.name] = primary_key.name
        for constraint in table.constraints:
            if isinstance(constraint, ForeignKeyConstraint) and isinstance(constraint.name, str):
                identity = (
                    table.name,
                    tuple(column.name for column in constraint.columns),
                    constraint.referred_table.name,
                )
                expected_fk[identity] = constraint.name
    renames: list[tuple[str, str, str]] = []
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            for table_name, constraint_name, kind, columns, referred_table in (
                await connection.execute(_CONSTRAINT_CATALOG)
            ).fetchall():
                if table_name not in Base.metadata.tables:
                    continue
                if kind == "p":
                    expected = expected_pk.get(table_name)
                    legacy = f"{table_name}_pkey"
                else:
                    identity = (table_name, tuple(columns or ()), referred_table)
                    expected = expected_fk.get(identity)
                    legacy = f"{table_name}_{'_'.join(columns or ())}_fkey"
                if expected is None or constraint_name != legacy:
                    continue
                await connection.execute(
                    # Identifiers from the catalog; DDL takes no bind params.
                    # nosemgrep
                    text(
                        f'ALTER TABLE "{table_name}" RENAME CONSTRAINT '
                        f'"{constraint_name}" TO "{expected}"'
                    )
                )
                renames.append((table_name, constraint_name, expected))
    finally:
        await engine.dispose()
    for table_name, old, new in renames:
        logger.info(
            "bootstrap normalization: renamed constraint %s on %s to %s", old, table_name, new
        )
    return renames


def _rename_unique_constraint_pairs(
    connection: Connection, diff: list[Any]
) -> list[tuple[str, str, str]]:
    """Apply a diff's remove+add unique pairs as ``RENAME CONSTRAINT`` statements.

    Alembic does not know renames: a unique constraint whose only difference
    is its name comes back as a remove of the old and an add of the new. For
    a pre-convention database that pair is exactly the convention rename
    (``users_email_key`` → ``uq_users_email``): same table, same columns.
    Such a pair is applied as the rename it is instead of refusing the
    database (CodeRabbit round 1, 2026-11-01); anything else in the diff
    stays a refusal. Idempotent: after the rename, the re-comparison has no
    pair to find. Every applied rename is logged at INFO.
    """
    removes = [
        op[1]
        for op in diff
        if len(op) == 2 and op[0] == "remove_constraint" and isinstance(op[1], UniqueConstraint)
    ]
    adds = [
        op[1]
        for op in diff
        if len(op) == 2 and op[0] == "add_constraint" and isinstance(op[1], UniqueConstraint)
    ]
    renames: list[tuple[str, str, str]] = []
    for removed in removes:
        old = removed.name
        if not old:
            continue
        columns = [column.name for column in removed.columns]
        match = next(
            (
                added
                for added in adds
                if added.name
                and added.table.name == removed.table.name
                and [column.name for column in added.columns] == columns
            ),
            None,
        )
        if match is None or match.name is None:
            continue
        renames.append((removed.table.name, old, match.name))
    for table_name, old, new in renames:
        connection.execute(
            # Identifiers from the catalog/metadata; DDL takes no bind params.
            # nosemgrep
            text(f'ALTER TABLE "{table_name}" RENAME CONSTRAINT "{old}" TO "{new}"')
        )
        logger.info(
            "bootstrap normalization: renamed unique constraint %s on %s to %s",
            old,
            table_name,
            new,
        )
    return renames


def _scratch_database_name(database_url: str) -> str:
    """The bootstrap's scratch database name, derived from the target's URL.

    Advisory locks are per-database: two bootstraps against different
    databases of one server do not serialise against each other, so a
    shared fixed scratch name would race its own drop/create. The name
    derives from the target's URL with its query options removed — same
    target, same name (a crashed run's leftover is found and pre-dropped
    again), and a changed connection option such as TLS does not move the
    scratch to a different name; different targets, different names — and
    it stays far under Postgres's 63-byte identifier limit.
    """
    target = make_url(database_url).set(query={}).render_as_string(hide_password=False)
    # sha1 names a scratch database — no security property is claimed.
    # nosemgrep
    digest = hashlib.sha1(target.encode(), usedforsecurity=False).hexdigest()
    return f"narrare_baseline_{digest[:8]}"


def _sidecar_url(database_url: str, database: str) -> str:
    """The URL's own server, aimed at another database on it — options kept.

    ``make_url`` rebuilds the URL with the credentials (encoded form
    included) and the query string intact, changing only the database name.
    Rendered with the password visible — ``str(URL)`` masks it since
    SQLAlchemy 2.1. The earlier string surgery — ``rsplit("/", 1)[0]`` plus
    concatenation — worked only for the plain shape: it dropped query
    options such as ``sslmode`` and mangled anything a percent-escaped
    password carried.
    """
    return make_url(database_url).set(database=database).render_as_string(hide_password=False)


async def _drop_scratch_database(admin_url: str, database: str) -> None:
    """Drop the bootstrap's scratch database, if it exists; leftovers included."""
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            # nosemgrep
            await connection.execute(text(f"DROP DATABASE IF EXISTS {database} WITH (FORCE)"))
    finally:
        await engine.dispose()


async def _baseline_metadata_or_refuse(config: Config, database_url: str) -> tuple[str, MetaData]:
    """Replay the baseline revision on a scratch database; reflect its schema.

    The first comparison target for an unversioned database is the
    *baseline* revision's replay (design D4, CodeRabbit round 1,
    2026-11-01): a database from the release era matches the schema it
    shipped with, and the bootstrap stamps that baseline so the normal flow
    upgrades it to head afterwards. The scratch lives on the same server —
    the admin URL is the database URL's own, with ``postgres`` as the
    database; testsupport's SERVER is the test server and wrong at runtime.
    Its name derives from the target's URL (``_scratch_database_name``),
    since the advisory lock serialises starts on *that* database only. It
    is dropped once the metadata is reflected, and a leftover from a
    crashed run is dropped with ``FORCE`` before the replay.

    A server this user may not sidecar a database on (no ``CREATE DATABASE``
    right) is a refusal naming the operator's way out — stamp the baseline
    by hand with alembic; a leftover scratch that could not be dropped is
    its own sentence. Every other failure surfaces unchanged.
    """
    baseline = baseline_revision(config)
    admin = _sidecar_url(database_url, "postgres")
    scratch = _scratch_database_name(database_url)
    scratch_url = _sidecar_url(database_url, scratch)
    admin_engine = create_async_engine(admin, isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as connection:
            # Best-effort pre-drop of this target's leftover (the name is
            # derived, so a crashed run's scratch is found again): a failure
            # here is carried into the refusal below if the CREATE then
            # fails on it — it never masks the CREATE's own error.
            leftover: str | None = None
            try:
                # nosemgrep
                await connection.execute(text(f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)"))
            except Exception as drop_exc:
                leftover = (
                    f"a leftover scratch database ({scratch}) could not be dropped "
                    f"first: {drop_exc}"
                )
            try:
                # nosemgrep
                await connection.execute(text(f"CREATE DATABASE {scratch}"))
            except Exception as exc:
                sqlstate = getattr(exc.__cause__, "sqlstate", None)
                if sqlstate == INSUFFICIENT_PRIVILEGE:
                    raise MigrationRefused(
                        "the bootstrap compares an unversioned database against the "
                        "baseline revision's replay on a scratch database "
                        f"({scratch}), and it could not be created: {exc}; grant this "
                        "user the right to CREATE DATABASE, or stamp the baseline by "
                        f"hand: alembic stamp {baseline}"
                    ) from exc
                if sqlstate == DUPLICATE_CATALOG:
                    # The CREATE can hit an existing scratch for two
                    # reasons: a leftover this user could not pre-drop, or
                    # a second target whose URL hash prefix collided with
                    # this one. Both are named, never a raw traceback.
                    prefix = leftover or (
                        f"the scratch name derived from this target ({scratch}) "
                        "collides with another target's"
                    )
                    raise MigrationRefused(
                        f"{prefix}; the replay cannot run until it is gone — drop "
                        f"{scratch} by hand, or stamp the baseline by hand: "
                        f"alembic stamp {baseline}"
                    ) from exc
                raise
    finally:
        await admin_engine.dispose()

    metadata = MetaData()
    previous = environ["NARRE_DATABASE_URL"]
    try:
        # env.py reads the URL from the environment only: the replay aims at
        # the scratch database, not at the caller's.
        environ["NARRE_DATABASE_URL"] = scratch_url
        await _extensions_or_refuse(scratch_url)
        await asyncio.to_thread(command.upgrade, config, baseline)
        engine = create_async_engine(scratch_url)
        try:
            async with engine.connect() as connection:
                await connection.run_sync(metadata.reflect)
        finally:
            await engine.dispose()
    finally:
        environ["NARRE_DATABASE_URL"] = previous
        # Best-effort cleanup: a failed drop here must not mask the run's
        # own error, and the next replay's pre-drop removes what this one
        # could not.
        with suppress(Exception):
            await _drop_scratch_database(admin, scratch)
    version_table = metadata.tables.get("alembic_version")
    if version_table is not None:
        metadata.remove(version_table)
    return baseline, metadata


async def _take_pre_migration_backup(
    database_url: str,
    *,
    pending: bool,
    has_tables: bool,
    backup: bool,
    backup_dir: Path | None,
) -> Path | None:
    """Take the pre-migration dump when the run is about to write (D5).

    Revisions are pending when the run will really write — a fresh replay,
    a first upgrade's stamp, a versioned one behind head — and the
    restorable copy happens then, but only when the database holds tables:
    the dump protects prose, and an empty schema has none. This caller owes
    none when ``backup=False``, and ``NARRE_MIGRATION_BACKUP=skip`` says
    the operator already took their own copy. ``BackupFailed`` becomes the
    refusal naming both ways out, so nothing migrates without its copy.
    """
    if not (
        pending
        and has_tables
        and backup
        and environ.get("NARRE_MIGRATION_BACKUP", "pg_dump") != "skip"
    ):
        return None
    directory = backup_dir or Path(environ.get("NARRE_BACKUP_DIR") or "./backups")
    try:
        return await dump_database(database_url, directory)
    except BackupFailed as exc:
        raise MigrationRefused(
            "the pre-migration dump failed and nothing was migrated: "
            f"{exc}; install postgresql-client so the dump can run, "
            "or set NARRE_MIGRATION_BACKUP=skip after taking your "
            "own copy of the database"
        ) from exc


async def _bootstrap_or_refuse(config: Config, engine: AsyncEngine, database_url: str) -> str:
    """Decide the stamp target for an unversioned table-bearing database (D4).

    Normalizes the pre-convention constraint names, compares the schema
    against the baseline revision's replay then the models at head — applying
    a remove+add unique pair as the convention rename and comparing again —
    and returns the matching target. Whatever still differs after both
    targets is refused, by name.
    """
    # The bootstrap (design D4, CodeRabbit round 1, 2026-11-01). First the
    # constraint names: a database created before the naming convention (D9)
    # carries Postgres's own PK and FK defaults, and alembic renders its
    # legacy-named uniques as remove+add pairs — both are renamed to the
    # convention's, not held against the database.
    await _normalize_legacy_pk_fk_names(database_url)
    baseline, baseline_metadata = await _baseline_metadata_or_refuse(config, database_url)
    head = head_revision(config)

    async def _compare(target: MetaData | None) -> list[Any]:
        async with engine.connect() as connection:
            return await connection.run_sync(
                lambda sync_connection: diff_against_models(config, sync_connection, target)
            )

    async def _apply_renames(target_diff: list[Any]) -> list[tuple[str, str, str]]:
        async with engine.begin() as connection:
            return await connection.run_sync(
                lambda sync_connection: _rename_unique_constraint_pairs(
                    sync_connection, target_diff
                )
            )

    # The two real populations of an unversioned database, in order
    # (CodeRabbit round 1, fix 2, 2026-11-01): the release era — equal to the
    # baseline revision's replay, stamped at the baseline so the upgrade
    # below carries it to head through every revision it missed — and the
    # models era (``reset_schema``, the API suite's client fixture, any
    # ``create_all``) — equal to the models at head, stamped at head with
    # nothing left to upgrade. In either case a remove+add pair of the same
    # unique constraint is the convention rename: applied as such, then the
    # same target is compared again. Whatever still differs after both
    # targets is the refusal's subject.
    stamp_target = head
    diff: list[Any] = []
    for target_revision, target_metadata in (
        (baseline, baseline_metadata),
        (head, None),
    ):
        diff = await _compare(target_metadata)
        if diff:
            renamed = await _apply_renames(diff)
            if renamed:
                diff = await _compare(target_metadata)
        if not diff:
            stamp_target = target_revision
            break
    if diff:
        raise MigrationRefused(
            "the database has tables but no migration history, and its "
            "schema matches neither the baseline revision "
            f"{baseline} nor the models at head ({_describe(diff)}); "
            "refusing to guess — align the schema with the models by "
            "hand or reset the database"
        )
    return stamp_target


async def prepare_database(
    database_url: str,
    *,
    backup: bool = True,
    backup_dir: Path | None = None,
    config: Config | None = None,
    before_migration: Callable[[], Awaitable[object]] | None = None,
    after_upgrade: Callable[[], Awaitable[object]] | None = None,
) -> MigrationOutcome:
    """Bring one database to the history's head, refusing to guess.

    The state the database starts in decides the path: a fresh one is
    replayed from nothing; one with tables but no ``alembic_version`` is
    bootstrapped — its constraint names are normalized to the naming
    convention's, and when the schema equals the *baseline* revision's
    replayed schema it is stamped at that baseline (the upgrade below
    carries it to head), else when it equals the models at head it is
    stamped at head with nothing left to upgrade, else refused with the
    differences named (design D4, CodeRabbit round 1, 2026-11-01); a
    versioned one is upgraded in
    place, but a revision outside this app's history is refused with both
    versions named, and so is an upgrade that ends anywhere but head. The
    config defaults to the repo's own history; a caller may pass another
    ``Config`` — a test pointing ``script_location`` at a copied history —
    and head, baseline, stamp and upgrade all follow it.

    The whole run — the extensions pre-step, the version reads, the
    pre-migration dump, the upgrade — executes under a session-level
    ``pg_advisory_lock`` held on its own connection: two concurrent starts
    serialise, and cannot race each other's extension catalog or replay;
    the second finds head already reached and does nothing. The lock is
    released in a ``finally``, so a failed run cannot hold the next one
    hostage. The URL write (below) sits inside that lock too: a second
    concurrent call waiting pre-lock must not overwrite the variable the
    first caller's alembic is about to read.

    While revisions are pending, the run is preceded by a ``pg_dump`` copy
    (design D5): a run that is about to write — a first upgrade's stamp, an
    upgrade behind head — either produces a restorable dump or migrates
    nothing. The copy runs only when the database holds tables: the
    dump protects prose, and an empty schema has none, so a fresh first boot
    takes none — which also keeps pg_dump out of the first boot's
    requirements (product owner, 2026-10-31). ``backup=False`` — a caller
    that owes no dump, the tests' gate — and
    ``NARRE_MIGRATION_BACKUP=skip`` — an operator who took their own copy —
    leave it out; the copy goes to ``backup_dir``, else ``NARRE_BACKUP_DIR``
    (default ``./backups``).

    env.py reads the URL from NARRE_DATABASE_URL — the only URL source — and
    drives alembic through an ``asyncio.run`` of its own, which cannot start
    while this coroutine's loop is running; the alembic commands therefore
    get a worker thread, and the lock keeps two such runs from overlapping
    (alembic's migration environment is not reentrant).

    The optional ``before_migration`` and ``after_upgrade`` hooks let the
    migration command run role provisioning and grants inside the same
    advisory lock: ``before_migration`` runs after the extensions pre-step and
    before the pre-migration dump; ``after_upgrade`` runs after the Alembic
    upgrade and before the final head check.
    """
    head = head_revision(config)
    config = config if config is not None else default_config()

    current: str | None = None
    bootstrapped = False
    backup_path: Path | None = None
    final: str | None = None
    engine = create_async_engine(database_url)
    # The lock's own connection, in autocommit: the session-level lock must
    # not ride on a transaction of the other engine's, and must survive the
    # whole run regardless of what those transactions do.
    lock_engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT")
    try:
        async with lock_engine.connect() as lock_connection:
            await lock_connection.execute(
                text("SELECT pg_advisory_lock(hashtext('narrare_migrations'))")
            )
            try:
                await require_supported_server(lock_connection)
                await _installation_guard(lock_connection)
                await promotion_guard(lock_connection, entry_point="migration")
                # Process-global by design: env.py takes the URL from the
                # environment only, and this is the migration command's process,
                # which owns the variable for its short life — nothing else
                # in the process re-reads it after import. Written inside
                # the lock: a second concurrent call waiting pre-lock must
                # not overwrite the URL the first caller's alembic is about
                # to read (CodeRabbit round 3, 2026-11-01).
                environ["NARRE_DATABASE_URL"] = database_url
                # Inside the lock: two cold starts must not race the CREATE
                # EXTENSION statements — the loser would die on the catalog.
                await _extensions_or_refuse(database_url)
                if before_migration is not None:
                    await before_migration()

                async with engine.connect() as connection:
                    current = await current_revision(connection)
                    has_tables = await _has_tables(connection)
                    if current is None and has_tables:
                        # A bootstrap candidate: tables but no history. The
                        # decision — normalize the constraint names, compare
                        # against the baseline revision, stamp or refuse —
                        # runs after the dump below, so no write of this run
                        # precedes the restorable copy (D5).
                        bootstrapped = True

                    if current is not None and current not in {
                        script.revision
                        for script in ScriptDirectory.from_config(config).walk_revisions()
                    }:
                        raise MigrationRefused(f"database is at {current}, this app knows {head}")

                    # The reads are done — end this transaction before any
                    # alembic command opens its own connections (D5's upgrade
                    # runs next): nothing of ours stays idle-in-transaction
                    # under it.
                    await connection.rollback()

                # Revisions are pending when the run will really write — a
                # fresh replay, a first upgrade's stamp, a versioned one
                # behind head — and the restorable copy happens then (D5).
                # The copy precedes the stamp below: a run with pending
                # revisions either produces it or migrates nothing.
                backup_path = await _take_pre_migration_backup(
                    database_url,
                    pending=(current is None or current != head),
                    has_tables=has_tables,
                    backup=backup,
                    backup_dir=backup_dir,
                )

                if bootstrapped:
                    stamp_target = await _bootstrap_or_refuse(config, engine, database_url)
                    await asyncio.to_thread(command.stamp, config, stamp_target)

                await asyncio.to_thread(command.upgrade, config, "head")
                if after_upgrade is not None:
                    await after_upgrade()

                # The re-read gets a fresh connection: the one above ended its
                # transaction before the upgrade, and its snapshot would be
                # stale anyway.
                async with engine.connect() as connection:
                    final = await current_revision(connection)
            finally:
                # The session ends below either way, but say the release out
                # loud. If this fails, the session is already gone — and with
                # it the lock — so it must not mask the run's own error.
                with suppress(Exception):
                    await lock_connection.execute(
                        text("SELECT pg_advisory_unlock(hashtext('narrare_migrations'))")
                    )
    finally:
        await engine.dispose()
        await lock_engine.dispose()
    if final != head:
        raise MigrationRefused(f"the upgrade ended at {final}, expected {head}")

    return MigrationOutcome(
        from_revision=current, to_revision=head, bootstrapped=bootstrapped, backup=backup_path
    )
