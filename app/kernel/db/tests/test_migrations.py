"""The migration gates (design D3) and ``prepare_database``'s refusal tests.

All four design gates live here: the history has exactly one head (D3.1), an
empty database replayed to head is indistinguishable from what the models
declare (D3.2 — the gate that keeps the two schema paths identical, D12), the
checked-in 0.2.0 snapshot bootstraps with its prose intact and is then carried
through the history's real post-baseline revision (D3.3 — the bootstrap path
plus the behind-head replay, constraint DDL against a table holding prose),
and the bootstrap branch stamps an equal models-built schema while
refusing a drifted or unknown-revision one by name (D3.4, D4, D6).

``prepare_database`` is the function the gates drive: the engine behind
``python -m app.kernel.db.migrate`` (which ``just db-init`` runs) and the
API suite's session fixture through ``init_schema``; the app's startup only
verifies the head with ``verify_database_ready`` and never migrates.
"""

import asyncio
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
from datetime import UTC, datetime
from os import environ, pathsep, utime
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from cryptography.fernet import Fernet
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, Uuid, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db import backup as backup_module
from app.kernel.db import migrate as migrate_module
from app.kernel.db import testsupport
from app.kernel.db.backup import BackupFailed, backup_command, dump_database
from app.kernel.db.init import reset_schema
from app.kernel.db.migrate import (
    UNDEFINED_TABLE,
    MigrationRefused,
    current_revision,
    default_config,
    diff_against_models,
    head_revision,
    prepare_database,
)
from app.kernel.db.revisions import (
    MAX_SERVER_MAJOR,
    REQUIRED_SERVER_MAJOR,
    server_refusal,
    supports_server,
)
from app.kernel.db.testsupport import drop_every_table
from app.kernel.secrets import KeyUnavailableError, load_key, save_key

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import IO

    from alembic.config import Config
    from sqlalchemy import Table
    from sqlalchemy.engine import Connection
    from sqlalchemy.ext.asyncio import AsyncEngine


@pytest.fixture(autouse=True)
def _restore_database_url() -> Iterator[None]:
    """Put ``NARRE_DATABASE_URL`` back after a test exported its own URL."""
    previous = environ.get("NARRE_DATABASE_URL")
    yield
    if previous is None:
        environ.pop("NARRE_DATABASE_URL", None)
    else:
        environ["NARRE_DATABASE_URL"] = previous


@pytest.fixture(autouse=True)
def _skip_migration_backups(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the gates from dumping on every run — the dump tests opt back in.

    Every ``prepare_database`` call here faces pending revisions, and the
    production answer — dump first — would fill ``./backups`` on every
    ``just test`` with copies of the test database. ``skip`` says an operator
    has taken their own copy; the tests that exercise the dump itself set
    ``NARRE_MIGRATION_BACKUP`` back to ``pg_dump``.
    """
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "skip")


def alembic_config(url: str) -> Config:
    """The repo's alembic.ini, aimed at the gate's database.

    env.py reads the URL from ``NARRE_DATABASE_URL`` — the only URL source —
    so aiming a run at a database means exporting it, the way
    ``app/conftest.py`` does for the whole suite. The autouse fixture above
    restores the previous value when the test ends.
    """
    environ["NARRE_DATABASE_URL"] = url
    return default_config()


def _diff_from_models(connection: Connection, url: str) -> list[Any]:
    """The comparison, on the sync facade ``run_sync`` hands over."""
    return diff_against_models(alembic_config(url), connection)


async def _models_diff(url: str) -> list[Any]:
    """The comparison, from a test's own engine."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(
                lambda sync_connection: _diff_from_models(sync_connection, url)
            )
    finally:
        await engine.dispose()


async def _version_row(url: str) -> str | None:
    """The database's ``alembic_version`` value, read directly."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            version: str | None = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            return version
    finally:
        await engine.dispose()


def test_migrations_have_one_head() -> None:
    assert head_revision().count(",") == 0 and head_revision()


def test_head_revision_refuses_zero_or_multiple_heads(tmp_path: Path) -> None:
    # head_revision() must refuse anything but exactly one head, so a branch
    # that slipped in (or an empty history) cannot be upgraded against
    # silently (issue #488). Real Alembic histories back both cases.
    from alembic.config import Config

    empty = tmp_path / "empty"
    (empty / "versions").mkdir(parents=True)
    empty_config = Config()
    empty_config.set_main_option("script_location", str(empty))
    with pytest.raises(MigrationRefused):
        head_revision(empty_config)

    multi = tmp_path / "multi"
    (multi / "versions").mkdir(parents=True)
    for revision_id in ("aaa", "bbb"):
        (multi / "versions" / f"{revision_id}_root.py").write_text(
            f"revision = {revision_id!r}\ndown_revision = None\n",
            encoding="utf-8",
        )
    multi_config = Config()
    multi_config.set_main_option("script_location", str(multi))
    with pytest.raises(MigrationRefused):
        head_revision(multi_config)


def test_head_revision_is_found_from_any_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``head_revision`` works from a directory that is not the repo root.

    Startup runs wherever the operator launched the app from; a
    ``script_location`` resolved against the process's working directory
    made this very first read of the history die with ``CommandError``
    everywhere but the repo root. The ini names its own location instead
    (``%(here)s``), so the history is found from any directory.
    """
    monkeypatch.chdir(tmp_path)
    head = head_revision()
    # The head is this history's: its id names a file in the versions
    # directory beside this test.
    versions = Path(__file__).parent.parent / "migrations" / "versions"
    assert any(file.name.startswith(f"{head}_") for file in versions.glob("*.py"))


def test_alembic_cli_imports_the_app_from_any_working_directory(tmp_path: Path) -> None:
    """The alembic CLI runs ``env.py`` from any directory, not only the repo root.

    ``prepend_sys_path`` was ``.``, resolved against the working directory, so
    from anywhere else ``env.py`` could not import ``app``. The ini names the
    repo root instead (``%(here)s``), the same way ``script_location`` does.
    The run reaches the head revision's explicit offline refusal, never an
    import error.
    """
    result = subprocess.run(  # noqa: S603  fixed argv: the CLI under test, no shell
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(migrate_module.ALEMBIC_INI),
            "upgrade",
            "head",
            "--sql",
        ],
        cwd=tmp_path,
        env={
            **environ,
            # Empty, not inherited: an exported repo root (the workaround this
            # fix retires) would import ``app`` without the ini's prepend path,
            # hiding the regression from whoever runs the test locally.
            "PYTHONPATH": "",
            "NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@localhost:1/offline",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0, result.stdout
    assert "is a data migration and requires an online connection" in result.stderr
    assert "No module named 'app'" not in result.stderr


async def test_empty_database_migrated_equals_the_models(url: str) -> None:
    # The gate's claim is about an *empty* database: whichever test ran before
    # this one left its tables behind, so the drop happens here, not only in
    # the module fixture (pytest-randomly shuffles this module).
    await drop_every_table(url)
    # env.py drives alembic through an asyncio.run of its own, which cannot
    # start inside this test's loop; the upgrade gets its own thread.
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    assert await _models_diff(url) == []
    # The diff above compares names and columns, not check timing: it cannot
    # see deferrability, so the same gate pins the property a diff is blind
    # to — the replayed history leaves the positions constraint DEFERRABLE
    # INITIALLY DEFERRED (the deferrable-positions revision), the form a
    # renumber needs. A history that rebuilt it plain would pass the diff
    # while every upgraded database refused reorders.
    # Red-first proof (2026-11-06): standing on the revision before
    # 10cb78d699b7, the catalog assertion below failed with its own message.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            deferrable, initially_deferred = (
                await connection.execute(
                    text(
                        "SELECT condeferrable, condeferred FROM pg_constraint "
                        "WHERE contype = 'u' AND conrelid = 'chapters'::regclass "
                        "AND conname = 'uq_chapters_novel_id_position'"
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert deferrable is True
    assert initially_deferred is True


async def test_the_provider_fk_restricts_and_the_attempt_key_index_sits(url: str) -> None:
    """The replayed history carries the delete backstop and the ledger's prune index.

    The models-vs-replay gate above compares names and columns; the FK's
    delete action and an index's presence are the properties a diff can
    miss, so the same gate pins them by catalog query — the
    deferrable-positions pin is the precedent. RESTRICT is the delete
    guard's atomic backstop (a cascade would silently drop a task's model
    behind a 204), and the ledger's created_at index serves the retention
    prune and the per-attempt idempotency look.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            delete_action: str | None = await connection.scalar(
                text(
                    "SELECT confdeltype FROM pg_constraint "
                    "WHERE conname = 'fk_provider_profiles_provider_id_llm_providers'"
                )
            )
            attempt_indexes: int | None = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes "
                    "WHERE indexname = 'ix_llm_attempt_keys_created_at'"
                )
            )
            calls_table: str | None = await connection.scalar(
                text("SELECT to_regclass('public.llm_calls')")
            )
    finally:
        await engine.dispose()
    assert delete_action == b"r"  # pg_constraint's code for RESTRICT (a bytea char)
    assert attempt_indexes == 1
    assert calls_table is None


async def test_the_series_title_index_is_unique_per_user_and_case_insensitive(url: str) -> None:
    """#902: the replayed history makes a series name unique per user at the
    database, on ``lower(title)``.

    The models-vs-replay diff cannot see an expression index, so the catalog
    is asked directly — the deferrable-positions pin is the precedent. The
    service's check remains the cheap answer; this index is what closes the
    check-then-insert window two concurrent creates can slip through.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            definition: str | None = await connection.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    "AND indexname = 'uq_series_user_id_lower_title'"
                )
            )
            single_column: int | None = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' "
                    "AND indexname = 'ix_series_user_id'"
                )
            )
    finally:
        await engine.dispose()
    assert definition is not None
    assert "UNIQUE INDEX" in definition
    assert "user_id" in definition
    assert "lower(" in definition and "title" in definition
    # The unique index opens with user_id, so the inherited single-column
    # index is pure write overhead (#749's shape) — neither schema path
    # declares it.
    assert single_column == 0


async def test_the_legacy_llm_indexes_are_gone_with_the_table(url: str) -> None:
    """The replayed history leaves no llm_calls indexes behind.

    The anonymous-usage cut drops the whole per-call table and its indexes;
    the models and history carry the same shape, so the models diff stays
    empty. The ledger's user index stands in its place for cascade scoping.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            legacy: int | None = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes WHERE indexname IN "
                    "('ix_llm_calls_user_id',"
                    " 'ix_llm_calls_user_id_profile_id_created_at',"
                    " 'ix_llm_calls_user_id_run_id',"
                    " 'ix_llm_calls_user_id_job_id')"
                )
            )
            ledger: int | None = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes "
                    "WHERE indexname = 'ix_llm_attempt_keys_user_id'"
                )
            )
    finally:
        await engine.dispose()
    assert legacy == 0
    assert ledger == 1


async def test_catalog_blind_spots_are_reported_by_the_models_diff(url: str) -> None:
    """Catalog-level drifts compare_metadata cannot see are named by the diff.

    The equality gate's diff is blind to primary-key structure, FK referential
    actions, unique-constraint deferrability, check constraints, and nullable
    changes when compare_nullable is off; the gate must report them so a
    missing migration cannot slip through.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    assert await _models_diff(url) == []

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            # PK structure: change composite PK columns on daily_words.
            await connection.execute(
                text('ALTER TABLE "daily_words" DROP CONSTRAINT "pk_daily_words"')
            )
            await connection.execute(text('ALTER TABLE "daily_words" ADD PRIMARY KEY ("novel_id")'))
            # FK action: flip llm_attempt_keys.user_id ondelete from CASCADE to RESTRICT.
            await connection.execute(
                text(
                    'ALTER TABLE "llm_attempt_keys" DROP CONSTRAINT '
                    '"fk_llm_attempt_keys_user_id_users"'
                )
            )
            await connection.execute(
                text(
                    'ALTER TABLE "llm_attempt_keys" ADD CONSTRAINT '
                    '"fk_llm_attempt_keys_user_id_users" '
                    'FOREIGN KEY ("user_id") REFERENCES "users" ("id") ON DELETE RESTRICT'
                )
            )
            # Unique deferrability: make chapters position constraint NOT DEFERRABLE.
            await connection.execute(
                text('ALTER TABLE "chapters" DROP CONSTRAINT "uq_chapters_novel_id_position"')
            )
            await connection.execute(
                text(
                    'ALTER TABLE "chapters" ADD CONSTRAINT "uq_chapters_novel_id_position" '
                    'UNIQUE ("novel_id", "position")'
                )
            )
            # Nullable: make novels.title nullable.
            await connection.execute(
                text('ALTER TABLE "novels" ALTER COLUMN "title" DROP NOT NULL')
            )
            # Check constraint: add a DB-only check constraint not declared by models.
            await connection.execute(
                text(
                    'ALTER TABLE "users" ADD CONSTRAINT "ck_users_email_not_empty" '
                    "CHECK (email <> '')"
                )
            )
    finally:
        await engine.dispose()

    diff = await _models_diff(url)
    rendered = " ".join(str(part) for op in diff for part in op if part is not None)
    assert "daily_words" in rendered
    assert "pk_daily_words" in rendered or "primary_key" in rendered
    assert "fk_llm_attempt_keys_user_id_users" in rendered
    assert "uq_chapters_novel_id_position" in rendered
    assert "novels" in rendered
    assert "title" in rendered
    assert "ck_users_email_not_empty" in rendered


async def test_blind_spot_drift_is_refused_by_name(url: str) -> None:
    """A catalog-level drift is refused by name, not stamped equal."""
    await reset_schema(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    'ALTER TABLE "llm_attempt_keys" DROP CONSTRAINT '
                    '"fk_llm_attempt_keys_user_id_users"'
                )
            )
            await connection.execute(
                text(
                    'ALTER TABLE "llm_attempt_keys" ADD CONSTRAINT '
                    '"fk_llm_attempt_keys_user_id_users" '
                    'FOREIGN KEY ("user_id") REFERENCES "users" ("id") ON DELETE RESTRICT'
                )
            )
    finally:
        await engine.dispose()

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url)

    message = str(refused.value)
    assert "fk_llm_attempt_keys_user_id_users" in message
    assert "llm_attempt_keys" in message


class _NameReadOnce:
    """A named constraint whose name answers one more read and is gone after
    that: the double that walks the comparison past the filter meant to keep a
    nameless constraint from ever reaching it."""

    _stored: str | None = None
    _reads_left: int | None = None

    @property
    def name(self) -> str | None:
        if self._reads_left is None:
            return self._stored
        left, self._reads_left = self._reads_left, self._reads_left - 1
        return self._stored if left >= 0 else None

    @name.setter
    def name(self, value: str | None) -> None:
        self._stored = value

    def lose_the_name_after_one_read(self) -> None:
        self._reads_left = 0


class _ForeignLosingItsName(_NameReadOnce, ForeignKeyConstraint):
    pass


class _UniqueLosingItsName(_NameReadOnce, UniqueConstraint):
    pass


async def test_a_foreign_key_that_lost_its_name_is_refused_by_name(url: str) -> None:
    """The comparison keeps named constraints only, so ``None`` never reaches
    the catalog. A constraint whose name is gone by the time it is compared is
    refused by name rather than looked up under ``None``."""
    from sqlalchemy import MetaData

    from app.kernel.db.base import Base
    from app.kernel.db.migrate import catalog_diffs

    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        md = MetaData()
        for table in Base.metadata.sorted_tables:
            table.to_metadata(md)
        guard = _ForeignLosingItsName(["user_id"], ["users.id"], name="fk_llm_attempt_keys_guard")
        md.tables["llm_attempt_keys"].append_constraint(guard)
        guard.lose_the_name_after_one_read()
        async with engine.connect() as connection:
            with pytest.raises(
                RuntimeError, match="a nameless foreign key reached the catalog comparison"
            ):
                await connection.run_sync(lambda sc: catalog_diffs(md, sc))
    finally:
        await engine.dispose()


async def test_a_unique_constraint_that_lost_its_name_is_refused_by_name(url: str) -> None:
    """The unique side of the same guard: a name withdrawn between the list and
    the comparison is refused by name, never compared as ``None``."""
    from sqlalchemy import MetaData

    from app.kernel.db.base import Base
    from app.kernel.db.migrate import catalog_diffs

    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        md = MetaData()
        for table in Base.metadata.sorted_tables:
            table.to_metadata(md)
        guard = _UniqueLosingItsName("email", name="uq_users_email_guard")
        md.tables["users"].append_constraint(guard)
        guard.lose_the_name_after_one_read()
        async with engine.connect() as connection:
            with pytest.raises(
                RuntimeError, match="a nameless unique constraint reached the catalog comparison"
            ):
                await connection.run_sync(lambda sc: catalog_diffs(md, sc))
    finally:
        await engine.dispose()


async def test_catalog_check_constraints_compare_by_name_not_definition(url: str) -> None:
    """A model-declared CHECK with Postgres-normalized definition is not a drift.

    Postgres rewrites CHECK expressions (casts, IN->ANY, whitespace), so a
    string comparison against the model-compiled SQL false-positives on valid
    constraints. The helper compares by name+presence; definition drift under
    the same name is an accepted blind spot, recorded here by design.
    """
    from sqlalchemy import CheckConstraint, MetaData

    from app.kernel.db.base import Base
    from app.kernel.db.migrate import catalog_diffs

    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    'ALTER TABLE "users" ADD CONSTRAINT "ck_users_email_shape" '
                    "CHECK (email <> '' AND char_length(email) > 3)"
                )
            )
        md = MetaData()
        for t in Base.metadata.sorted_tables:
            t.to_metadata(md)
        users = md.tables["users"]
        users.append_constraint(
            CheckConstraint("email <> '' AND char_length(email) > 3", name="ck_users_email_shape")
        )
        async with engine.connect() as connection:
            diff = await connection.run_sync(lambda sc: catalog_diffs(md, sc))
    finally:
        await engine.dispose()
    assert diff == []


async def test_catalog_check_constraints_cover_column_level_checks(url: str) -> None:
    """Column-level model CHECK constraints are not reported as unexpected."""
    from sqlalchemy import CheckConstraint, MetaData

    from app.kernel.db.base import Base
    from app.kernel.db.migrate import catalog_diffs

    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    'ALTER TABLE "users" ADD CONSTRAINT "ck_users_email_not_empty_col" '
                    "CHECK (email <> '')"
                )
            )
        md = MetaData()
        for t in Base.metadata.sorted_tables:
            t.to_metadata(md)
        users = md.tables["users"]
        users.c.email.constraints.add(
            CheckConstraint("email <> ''", name="ck_users_email_not_empty_col")
        )
        async with engine.connect() as connection:
            diff = await connection.run_sync(lambda sc: catalog_diffs(md, sc))
    finally:
        await engine.dispose()
    assert diff == []


# The snapshot the gate below loads: the release schema, checked in. Produced
# once by replaying the history to head on a scratch database — gate D3.2
# proves migrated == models, so the dump is the models' schema by
# construction — with ``pg_dump --schema-only --no-owner --no-privileges``,
# then stripped of the ``alembic_version`` table, the ``CREATE EXTENSION``
# lines and pg_dump's \restrict/\unrestrict psql guards (which carry a random
# token): the version table is the history's own bookkeeping, the extensions
# are the pre-step ``prepare_database`` runs before anything else, and the
# guards are psql meta-commands asyncpg cannot run. No row is the 0.2.0
# exception — that release predates the history, so its snapshot bootstraps.
# Releases after 0.2.0 ship the row (the design's snapshot rule: hand-appended,
# since a schema-only dump never emits data) and exercise the versioned path.
SNAPSHOT = Path(__file__).parent / "fixtures" / "schema_0.2.0.sql"


def _split_sql_statements(script: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    i = 0
    n = len(script)
    in_single = False
    dollar_tag: str | None = None
    in_comment = False
    while i < n:
        if in_comment:
            current.append(script[i])
            if script[i] == "\n":
                in_comment = False
            i += 1
            continue
        if not in_single and dollar_tag is None and script.startswith("--", i):
            in_comment = True
            current.append(script[i])
            i += 1
            continue
        if in_single:
            current.append(script[i])
            if script[i] == "'":
                if i + 1 < n and script[i + 1] == "'":
                    current.append(script[i + 1])
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if dollar_tag is not None:
            if script.startswith(dollar_tag, i):
                current.append(dollar_tag)
                i += len(dollar_tag)
                dollar_tag = None
                continue
            current.append(script[i])
            i += 1
            continue
        if script[i] == "'":
            in_single = True
            current.append(script[i])
            i += 1
            continue
        if script[i] == "$":
            j = script.find("$", i + 1)
            if j != -1:
                tag = script[i : j + 1]
                if tag == "$$" or (
                    len(tag) > 2
                    and tag[1:-1].isidentifier()
                    and tag.startswith("$")
                    and tag.endswith("$")
                ):
                    dollar_tag = tag
                    current.append(tag)
                    i = j + 1
                    continue
        if script[i] == ";" and i + 1 < n and script[i + 1] == "\n":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            i += 2
            continue
        current.append(script[i])
        i += 1
    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


async def _load_snapshot(database_url: str, snapshot: Path) -> None:
    """The snapshot's DDL, statement by statement, in one transaction.

    pg_dump writes plain, semicolon-terminated SQL with no function bodies,
    so the statements separate on ``;`` at end of line — a boundary no
    string literal in this fixture contains — and the ``--`` comment lines
    it interleaves (statement headers, the dump banner) drop out per chunk.
    One transaction: the database goes from empty to the release schema, or
    not at all.
    """
    script = await asyncio.to_thread(snapshot.read_text, encoding="utf-8")
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            for chunk in _split_sql_statements(script):
                statement = "\n".join(
                    line for line in chunk.splitlines() if not line.lstrip().startswith("--")
                ).strip()
                if statement:
                    await connection.execute(text(statement))
    finally:
        await engine.dispose()


async def _seed_prose(database_url: str) -> tuple[Any, Any, str, str]:
    """The prose seed the bootstrap gates load: a user, a novel and its chapter.

    Returns ``(novel_id, chapter_id, title, body)`` — the ids the prose is
    read back by, and the title and body the byte-identity assertions name.
    """
    novel_id, chapter_id = uuid4(), uuid4()
    title, body = "Die Prüfung", "Wort für Wort"
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": LOCAL_USER_ID},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                    "VALUES (:id, :user_id, :title, now(), now())"
                ),
                {"id": novel_id, "user_id": LOCAL_USER_ID, "title": title},
            )
            await connection.execute(
                text(
                    "INSERT INTO chapters (id, user_id, novel_id, title, position, body, "
                    "created_at, updated_at) "
                    "VALUES (:id, :user_id, :novel_id, :title, 0, :body, now(), now())"
                ),
                {
                    "id": chapter_id,
                    "user_id": LOCAL_USER_ID,
                    "novel_id": novel_id,
                    "title": title,
                    "body": body,
                },
            )
    finally:
        await engine.dispose()
    return novel_id, chapter_id, title, body


async def _seed_prose_on_scenes(database_url: str) -> tuple[Any, Any, str, str]:
    """The prose seed for a models-built schema: a user, a novel, its chapter
    shell and the scene that carries the prose (W4 §5).

    ``_seed_prose`` writes ``chapters.body`` for the 0.2.0 snapshot the bootstrap
    gates replay; a models-built database has no such column — the prose lives
    on the scene — so this seed lands it there. Returns the same
    ``(novel_id, chapter_id, title, body)`` shape the byte-identity assertions name.
    """
    novel_id, chapter_id, scene_id = uuid4(), uuid4(), uuid4()
    title, body = "Die Prüfung", "Wort für Wort"
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": LOCAL_USER_ID},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                    "VALUES (:id, :user_id, :title, now(), now())"
                ),
                {"id": novel_id, "user_id": LOCAL_USER_ID, "title": title},
            )
            await connection.execute(
                text(
                    "INSERT INTO chapters (id, user_id, novel_id, title, position, "
                    "created_at, updated_at) "
                    "VALUES (:id, :user_id, :novel_id, :title, 0, now(), now())"
                ),
                {"id": chapter_id, "user_id": LOCAL_USER_ID, "novel_id": novel_id, "title": title},
            )
            await connection.execute(
                text(
                    "INSERT INTO scenes (id, user_id, chapter_id, position, title, body, "
                    "created_at, updated_at) "
                    "VALUES (:id, :user_id, :chapter_id, 1, '', :body, now(), now())"
                ),
                {"id": scene_id, "user_id": LOCAL_USER_ID, "chapter_id": chapter_id, "body": body},
            )
    finally:
        await engine.dispose()
    return novel_id, chapter_id, title, body


async def test_release_snapshot_upgrades_without_losing_prose(url: str) -> None:
    """This release's 0.2.0 snapshot bootstraps with its prose intact (D3.3).

    The fixture is this release's checked-in schema (0.2.0), and it carries
    no ``alembic_version`` — 0.2.0 predates the history, the one bootstrap-
    exception release (releases after it ship the row per the design's
    snapshot rule and exercise the versioned path) — so this gate exercises
    the bootstrap path: exactly the upgrade the
    go-live release performs on databases created by ``create_all``. The
    bootstrap stamps the baseline, and the history's post-baseline revision
    — the unique chapter positions — then replays for real: constraint DDL
    runs against a table that already holds a chapter, and the prose is
    read back byte-identical on the far side. This is the behind-head
    replay the gate exists for, through real history.
    """
    # The gate's claim is about the snapshot's database alone: whichever test
    # ran before this one left its tables behind, so the drop happens here,
    # not only in the module fixture (pytest-randomly shuffles this module).
    await drop_every_table(url)
    await _load_snapshot(url, SNAPSHOT)

    novel_id, chapter_id, title, body = await _seed_prose(url)

    outcome = await prepare_database(url, backup=False)
    assert outcome.from_revision is None
    assert outcome.bootstrapped is True  # no history in the dump: the stamp, not a replay
    assert outcome.to_revision == head_revision()

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            # The prose survives the upgrade on the chapter's wrapped scene:
            # the scene step (666563abba5d) carried chapters.body into one scene
            # and the body drop (58fcdeca1503) retired the shell's column, so the
            # far side reads the prose from the scene, byte-identical (W4 §5).
            scene_body: str | None = await connection.scalar(
                text("SELECT body FROM scenes WHERE chapter_id = :id"), {"id": chapter_id}
            )
            novel_title: str | None = await connection.scalar(
                text("SELECT title FROM novels WHERE id = :id"), {"id": novel_id}
            )
    finally:
        await engine.dispose()
    assert scene_body is not None and scene_body.encode("utf-8") == body.encode("utf-8")
    assert novel_title == title
    assert await _models_diff(url) == []  # the stamped schema is still the models'
    assert await _version_row(url) == head_revision()


# ---------------------------------------------------------------------------
# A data-carrying replay: the provider step's backfill
# ---------------------------------------------------------------------------

PROVIDER_STEP_PREDECESSOR = "1da751030eab"
"""The revision before the provider step, named as the replay's first stop.

A hardcoded id reads better here than a walk of the script directory: what
the test is about is exactly what lies between the two upgrades, and history
growing above the provider step does not change that. The second upgrade to
head replays the provider step for real — and anything honest that lands
between the two revisions later on, which is the point of replaying to head
rather than to the provider revision alone.
"""


async def test_the_provider_step_gives_every_profile_a_provider(url: str) -> None:
    """The provider backfill is 1:1: the profile's own id becomes the provider's.

    The gate replays real history over real rows — the shape an upgraded
    deployment has: upgrade to the revision before the provider step, insert
    profiles the old way (no ``provider_id`` column yet) for two different
    users, upgrade to head. Each profile then gets exactly one provider
    carrying its own endpoint and key, and points at it by its own id — the
    mapping that keeps the stored key material (the ciphertext column, and
    the keychain plaintext keyed by that id) valid from either side. The
    second user is the point: a backfill that copied only the first user's
    rows — or mixed the two users' rows up — must fail here, because the
    NOT NULL pointer and the user_id both come out per profile, not per table.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), PROVIDER_STEP_PREDECESSOR)

    first_user, first_profile = uuid4(), uuid4()
    second_user, second_profile = uuid4(), uuid4()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            for user_id in (first_user, second_user):
                await connection.execute(
                    text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                    {"id": user_id},
                )
            for user_id, profile_id, name, base_url, hint in (
                (
                    first_user,
                    first_profile,
                    "OpenCode Go",
                    "https://opencode.ai/inference/go/openai/v1",
                    "1234",
                ),
                (
                    second_user,
                    second_profile,
                    "Zweite Stelle",
                    "https://zweit.example/v1",
                    "abcd",
                ),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO provider_profiles (id, user_id, name, kind, base_url, "
                        "api_key, api_key_hint, is_default, created_at, updated_at) "
                        "VALUES (:id, :user_id, :name, :kind, :base_url, :api_key, :api_key_hint, "
                        "true, now(), now())"
                    ),
                    {
                        "id": profile_id,
                        "user_id": user_id,
                        "name": name,
                        "kind": "openai-chat",
                        "base_url": base_url,
                        "api_key": f"gAAAA-ciphertext-{hint}",
                        "api_key_hint": hint,
                    },
                )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            providers: int | None = await connection.scalar(
                text("SELECT count(*) FROM llm_providers")
            )
            rows = (
                await connection.execute(
                    text(
                        "SELECT p.id, p.user_id, p.provider_id, p.name,"
                        " v.id, v.user_id, v.name, v.kind, v.base_url,"
                        " v.models_url, v.vendor, v.api_key, v.api_key_hint"
                        " FROM provider_profiles p JOIN llm_providers v ON v.id = p.provider_id"
                        " ORDER BY p.name"
                    )
                )
            ).all()
    finally:
        await engine.dispose()

    # Two profiles in, two providers out — no orphans, no copies, no NULLs.
    assert providers == 2
    assert len(rows) == 2
    facts: dict[str, tuple[str, str, str, str]] = {}
    for (
        profile_id,
        profile_user_id,
        linked_provider_id,
        profile_name,
        provider_id_column,
        provider_user_id,
        provider_name,
        provider_kind,
        provider_base_url,
        provider_models_url,
        provider_vendor,
        provider_api_key,
        provider_api_key_hint,
    ) in rows:
        assert linked_provider_id == profile_id  # the profile's own id — nothing guessed
        assert provider_id_column == profile_id
        assert (provider_user_id, provider_name, provider_kind) == (
            profile_user_id,
            profile_name,
            "openai-chat",
        )
        assert provider_models_url is None and provider_vendor is None
        # Keyed by the profile's name: per-user copying, named for the two
        # rows — each profile's facts land on its own provider under its own
        # user; a partial or crossed backfill mismatches right here.
        facts[str(profile_name)] = (
            str(profile_user_id),
            str(provider_base_url),
            str(provider_api_key),
            str(provider_api_key_hint),
        )
    assert facts["OpenCode Go"] == (
        str(first_user),
        "https://opencode.ai/inference/go/openai/v1",
        "gAAAA-ciphertext-1234",
        "1234",
    )
    assert facts["Zweite Stelle"] == (
        str(second_user),
        "https://zweit.example/v1",
        "gAAAA-ciphertext-abcd",
        "abcd",
    )


# ---------------------------------------------------------------------------
# A data-carrying replay: the language widening
# ---------------------------------------------------------------------------

WIDENING_STEP_PREDECESSOR = "12fc7ddcec6f"
"""The revision before the widening, named as the replay's first stop.

The provider-step precedent: a hardcoded id reads better here than a walk of
the script directory — what the test is about is exactly what lies between the
two upgrades, and history growing above the widening does not change that.
The second upgrade to head replays the widening for real over rows written in
the old columns' shape.
"""


async def column_width(database_url: str, table: str, column: str) -> int | None:
    """The column's declared maximum length, straight from the catalog."""
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            width: int | None = await connection.scalar(
                text(
                    "SELECT character_maximum_length FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :table "
                    "AND column_name = :column"
                ),
                {"table": table, "column": column},
            )
            return width
    finally:
        await engine.dispose()


async def test_the_language_widening_keeps_every_stored_tag(url: str) -> None:
    """The widening changes the type, never the data: stored tags survive.

    The gate replays real history over real rows — upgrade to the revision
    before the widening, insert a user and a novel the way the old schema
    holds them (a tag and NULL), upgrade to head. Both stored values come out
    unchanged and both columns are 64 characters wide, the registry's ceiling.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), WIDENING_STEP_PREDECESSOR)

    user_id, novel_id = uuid4(), uuid4()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, locale, created_at) VALUES (:id, :locale, now())"),
                {"id": user_id, "locale": "de"},
            )
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": uuid4()},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, language, created_at, updated_at) "
                    "VALUES (:id, :user_id, :title, :language, now(), now())"
                ),
                {
                    "id": novel_id,
                    "user_id": user_id,
                    "title": "Der Nebel",
                    "language": "en-GB",
                },
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                    "VALUES (:id, :user_id, :title, now(), now())"
                ),
                {"id": uuid4(), "user_id": user_id, "title": "Ohne Sprache"},
            )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            user_locales = [
                row[0]
                for row in (
                    await connection.execute(
                        text("SELECT locale FROM users ORDER BY locale NULLS LAST")
                    )
                ).all()
            ]
            novel_languages = [
                row[0]
                for row in (
                    await connection.execute(
                        text("SELECT language FROM novels ORDER BY language NULLS LAST")
                    )
                ).all()
            ]
    finally:
        await engine.dispose()

    assert user_locales == ["de", None]
    assert novel_languages == ["en-GB", None]
    assert await column_width(url, "users", "locale") == 64
    assert await column_width(url, "novels", "language") == 64


# ---------------------------------------------------------------------------
# A data-carrying replay: the atelier answers move to the user row (#905)
# ---------------------------------------------------------------------------

ATELIER_STEP_PREDECESSOR = "25f1cd5a386a"
"""The revision before the atelier step, named as the replay's first stop.

The provider-step precedent: a hardcoded id reads better here than a walk of
the script directory — what the test is about is exactly what lies between the
two upgrades. The second upgrade to head replays the atelier backfill for real
over rows written before the user columns existed.
"""


async def test_the_atelier_step_backfills_each_user_from_its_oldest_novel(url: str) -> None:
    """Each user's oldest book supplies that user's four atelier answers.

    The gate replays real history over real rows: upgrade to the revision
    before the atelier step, seed two users with two differently aged novels
    each and a third user with none, upgrade to head. The oldest book wins per
    user, archived books count as the pre-#905 create path counted them,
    and the user without a novel keeps the honest NULLs. Two users are the
    point: a backfill that copied only the first user's rows, or mixed them
    up, must fail here.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), ATELIER_STEP_PREDECESSOR)

    first_user, second_user, bare_user = uuid4(), uuid4(), uuid4()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            for user_id in (first_user, second_user, bare_user):
                await connection.execute(
                    text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                    {"id": user_id},
                )
            novels = (
                # user, age in days, archived, (typology, form, role, canon)
                (first_user, 300, False, ("plotter", "three-act", "archivar", 2)),
                (first_user, 100, False, ("pantser", "save-the-cat", "coautor", 4)),
                (second_user, 400, True, ("plantser", "heros-journey", "lektor", 5)),
                (second_user, 50, False, ("plotter", "three-act", "sparring", 1)),
            )
            for index, (user_id, age, archived, answers) in enumerate(novels):
                await connection.execute(
                    text(
                        "INSERT INTO novels (id, user_id, title, author_typology,"
                        " dramatic_form, ai_role, canon_strictness, created_at,"
                        " updated_at, archived_at)"
                        " VALUES (:id, :user_id, :title, :author_typology,"
                        " :dramatic_form, :ai_role, :canon_strictness,"
                        " now() - make_interval(days => :age), now(),"
                        " CASE WHEN :archived THEN now() END)"
                    ),
                    {
                        "id": uuid4(),
                        "user_id": user_id,
                        "title": f"Buch {index}",
                        "author_typology": answers[0],
                        "dramatic_form": answers[1],
                        "ai_role": answers[2],
                        "canon_strictness": answers[3],
                        "age": age,
                        "archived": archived,
                    },
                )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT id, author_typology, dramatic_form, ai_role,"
                        " canon_strictness FROM users"
                    )
                )
            ).all()
    finally:
        await engine.dispose()

    facts: dict[str, tuple[object, ...]] = {str(user_id): tuple(rest) for user_id, *rest in rows}
    assert facts[str(first_user)] == ("plotter", "three-act", "archivar", 2)
    # The second user's oldest book is archived; archiving organizes the
    # shelf, it does not erase the answers the atelier inherits.
    assert facts[str(second_user)] == ("plantser", "heros-journey", "lektor", 5)
    assert facts[str(bare_user)] == (None, None, None, None)


async def test_the_atelier_revision_refuses_a_downgrade(url: str) -> None:
    """The atelier step carries the house refusal, never a silent down.

    ADR-103:197-199 and ``CONTRIBUTING.md:162-163``: the way back is the
    pre-migration dump, not a downward script. A refused run leaves the
    database at head and the four new columns in place — a downgrade that
    quietly dropped them would strand the atelier answers the setup write and
    the backfill just installed.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    head = head_revision()

    with pytest.raises(RuntimeError) as refused:
        await asyncio.to_thread(command.downgrade, alembic_config(url), ATELIER_STEP_PREDECESSOR)
    assert "downgrade is not supported" in str(refused.value)
    assert "pre-migration dump" in str(refused.value)
    assert await _version_row(url) == head

    # The refusal changed nothing: all four atelier columns still stand.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            columns = {
                row[0]
                for row in (
                    await connection.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = 'public' AND table_name = 'users' "
                            "AND column_name IN ('author_typology', 'dramatic_form', "
                            "'ai_role', 'canon_strictness')"
                        )
                    )
                ).all()
            }
    finally:
        await engine.dispose()
    assert columns == {"author_typology", "dramatic_form", "ai_role", "canon_strictness"}


# ---------------------------------------------------------------------------
# A data-carrying replay: the scene step's wrap (W4 design §5)
# ---------------------------------------------------------------------------

SCENE_STEP_PREDECESSOR = "9c651aea0d75"
"""The revision before the scene step, named as the replay's first stop.

The provider-step precedent: a hardcoded id reads better here than a walk of
the script directory — what the test is about is exactly what lies between the
two upgrades, and history growing above the scene step does not change that.
The second upgrade to head replays the scene step for real: the wrap runs
against chapters that already hold prose, the shape an upgraded deployment has.
"""


async def _seed_chapters_with_prose(
    database_url: str,
) -> list[tuple[UUID, UUID, UUID, str, int]]:
    """Chapters the way the pre-scene schema holds them: prose on the chapter.

    Two users, so a wrap that crossed ownership would surface; the first user's
    novel carries three chapters (a multi-word body with umlauts, an empty body,
    a whitespace-only body), the second user's novel one chapter. Returns
    ``(chapter_id, novel_id, user_id, body, word_count)`` per chapter — the word
    count is the whitespace-token rule the shelf counts by, computed here over
    the seeds' plain spaces so the re-derivation assertion has an expected value.
    """
    first_user, second_user = uuid4(), uuid4()
    first_novel, second_novel = uuid4(), uuid4()
    seeds = [
        (first_user, first_novel, 0, "Die Prüfung", "Wort für Wort, eines nach dem anderen."),
        (first_user, first_novel, 1, "Leere", ""),
        (first_user, first_novel, 2, "Nur Leerraum", "   \t  "),
        (second_user, second_novel, 0, "Zweites Buch", "A second voice, counted on its own."),
    ]
    rows: list[tuple[UUID, UUID, UUID, str, int]] = []
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            for user_id in (first_user, second_user):
                await connection.execute(
                    text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                    {"id": user_id},
                )
            for novel_id, user_id, title in (
                (first_novel, first_user, "Erstes Buch"),
                (second_novel, second_user, "Zweites Buch"),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                        "VALUES (:id, :user_id, :title, now(), now())"
                    ),
                    {"id": novel_id, "user_id": user_id, "title": title},
                )
            for user_id, novel_id, position, title, body in seeds:
                chapter_id = uuid4()
                await connection.execute(
                    text(
                        "INSERT INTO chapters (id, user_id, novel_id, title, position, body, "
                        "created_at, updated_at) "
                        "VALUES (:id, :user_id, :novel_id, :title, :position, :body, now(), now())"
                    ),
                    {
                        "id": chapter_id,
                        "user_id": user_id,
                        "novel_id": novel_id,
                        "title": title,
                        "position": position,
                        "body": body,
                    },
                )
                rows.append((chapter_id, novel_id, user_id, body, len(body.split())))
    finally:
        await engine.dispose()
    return rows


async def test_the_scene_step_wraps_every_chapter_body_into_one_scene(url: str) -> None:
    """Every chapter's prose lands in exactly one scene, byte-identical (W4 §5).

    The gate replays real history over real rows: upgrade to the revision before
    the scene step, seed chapters the old way (prose on ``chapters.body``) for
    two users, upgrade to head. Each chapter then owns exactly one scene at
    position 1 with an empty title and no setting/story_time, carrying the
    chapter's own user and its prose byte-for-byte — empty and whitespace-only
    bodies included, so an empty chapter wraps to an empty scene, not to nothing.
    The word counts re-derive from the wrapped prose: per scene and per novel they
    equal the seeds' counts, so the shelf's figures keep their shape across the
    move and nothing is double-counted or crossed between users.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), SCENE_STEP_PREDECESSOR)
    seeds = await _seed_chapters_with_prose(url)

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            scene_count: int | None = await connection.scalar(text("SELECT count(*) FROM scenes"))
            rows = (
                await connection.execute(
                    text(
                        "SELECT s.chapter_id, s.user_id, s.position, s.title, s.body,"
                        " s.setting, s.story_time, c.user_id, c.novel_id"
                        " FROM scenes s JOIN chapters c ON c.id = s.chapter_id"
                    )
                )
            ).all()
    finally:
        await engine.dispose()

    # One scene per chapter — no orphans, no copies, no chapter left unwrapped.
    assert scene_count == len(seeds)
    assert len(rows) == len(seeds)
    by_chapter = {str(row[0]): row for row in rows}
    assert len(by_chapter) == len(seeds)

    expected_totals: dict[UUID, int] = {}
    actual_totals: dict[UUID, int] = {}
    for chapter_id, novel_id, user_id, body, words in seeds:
        row = by_chapter[str(chapter_id)]
        scene_user, position, title, scene_body, setting, story_time, chapter_user = row[1:8]
        assert position == 1
        assert title == ""
        assert setting is None and story_time is None
        # Ownership rides the chapter's chain: the scene's user is the chapter's.
        assert scene_user == chapter_user == user_id
        assert scene_body.encode("utf-8") == body.encode("utf-8")
        assert len(scene_body.split()) == words  # the count re-derives from the scene prose
        expected_totals[novel_id] = expected_totals.get(novel_id, 0) + words
        actual_totals[novel_id] = actual_totals.get(novel_id, 0) + len(scene_body.split())
    # The per-novel totals are unchanged by the wrap — the shelf's shape survives.
    assert actual_totals == expected_totals


async def test_the_scenes_positions_constraint_is_deferrable_after_replay(url: str) -> None:
    """The replayed history leaves scene positions DEFERRABLE INITIALLY DEFERRED.

    The chapters pin's precedent (``test_empty_database_migrated_equals_the_models``):
    the models-vs-replay diff cannot see deferrability, so the gate pins the
    property a diff is blind to by catalog query. A scene reorder passes through
    intermediate states the plain form refuses; the check belongs at commit. A
    history that rebuilt the constraint plain would pass the diff while every
    upgraded database refused scene reorders.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            deferrable, initially_deferred = (
                await connection.execute(
                    text(
                        "SELECT condeferrable, condeferred FROM pg_constraint "
                        "WHERE contype = 'u' AND conrelid = 'scenes'::regclass "
                        "AND conname = 'uq_scenes_chapter_id_position'"
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert deferrable is True
    assert initially_deferred is True


async def test_the_scene_step_refuses_a_destructive_downgrade(url: str) -> None:
    """The way back is the pre-migration dump, not a destructive down (D6/ADR-103).

    Every revision in this history refuses a downward run that would drop data;
    the scene step is no exception — downgrading would drop the wrapped scenes.
    The gate pins the refusal and that it is clean: the version row stays at head
    and the wrapped prose still stands, so a refused downgrade leaves the database
    exactly as the upgrade left it. The restorable copy ``prepare_database`` takes
    before the upgrade (D5) is the operator's way back. Called on the revision
    module: newer revisions sit at head, so ``command.downgrade`` would stop at
    the first of those instead of at this one.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), SCENE_STEP_PREDECESSOR)
    seeds = await _seed_chapters_with_prose(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    head = head_revision()
    assert await _version_row(url) == head

    revision = ScriptDirectory.from_config(default_config()).get_revision("666563abba5d")
    assert revision is not None
    with pytest.raises(RuntimeError) as refused:
        revision.module.downgrade()
    assert "downgrade is not supported" in str(refused.value)
    assert "pre-migration dump" in str(refused.value)

    # The refusal changed nothing: still at head, every wrapped scene still there.
    assert await _version_row(url) == head
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            scene_count: int | None = await connection.scalar(text("SELECT count(*) FROM scenes"))
    finally:
        await engine.dispose()
    assert scene_count == len(seeds)


async def test_the_series_title_revision_refuses_a_downgrade(url: str) -> None:
    """The new revision carries the house refusal, never a silent pass.

    ADR-103: the way back is the pre-migration dump, not a downward script.
    The refused run leaves the database at head and the index in place — a
    downgrade that quietly dropped the constraint would reopen #902. Called on
    the revision module: newer revisions sit at head, so ``command.downgrade``
    would stop at the first of those instead of at this one.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    head = head_revision()

    revision = ScriptDirectory.from_config(default_config()).get_revision("25f1cd5a386a")
    assert revision is not None
    with pytest.raises(RuntimeError) as refused:
        revision.module.downgrade()
    assert "downgrade is not supported" in str(refused.value)
    assert "pre-migration dump" in str(refused.value)
    assert await _version_row(url) == head

    # The refusal changed nothing: the constraint that closes #902 still
    # stands, so the docstring's "the index in place" is what the test shows.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            kept: int | None = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' "
                    "AND indexname = 'uq_series_user_id_lower_title'"
                )
            )
    finally:
        await engine.dispose()
    assert kept == 1


def test_the_merge_revision_refuses_a_downgrade() -> None:
    """The head-joining merge carries the house refusal, not a silent ``pass`` (#712).

    A merge revision has no downward script, and a ``pass`` reports success
    where every sibling names the refusal. The next revision drafted from its
    shape would inherit the silent success. The way back is the same one every
    sibling names: the pre-migration dump.
    """
    revision = ScriptDirectory.from_config(default_config()).get_revision("1da751030eab")
    assert revision is not None
    with pytest.raises(RuntimeError) as refused:
        revision.module.downgrade()
    assert "downgrade is not supported" in str(refused.value)
    assert "pre-migration dump" in str(refused.value)


# ---------------------------------------------------------------------------
# prepare_database — the migration command's entry point (D3.4, D4, D6)
# ---------------------------------------------------------------------------


async def test_fresh_database_is_upgraded(url: str) -> None:
    """An empty database is replayed from nothing — no bootstrap, no stamp."""
    await drop_every_table(url)

    outcome = await prepare_database(url)

    assert outcome.from_revision is None
    assert outcome.bootstrapped is False
    assert outcome.to_revision == head_revision()
    assert await _version_row(url) == head_revision()


async def test_models_created_database_is_stamped(url: str) -> None:
    """A models-built schema earns the history's version row and no DDL (D4)."""
    await reset_schema(url)
    user_id = uuid4()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": user_id},
            )
    finally:
        await engine.dispose()

    outcome = await prepare_database(url)

    assert outcome.from_revision is None
    assert outcome.bootstrapped is True
    assert outcome.to_revision == head_revision()
    # No DDL happened: the stamp writes the version row only — the seeded row
    # survives, the schema still equals the models', and the version is head.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            users: int | None = await connection.scalar(text("SELECT count(*) FROM users"))
            assert users == 1
    finally:
        await engine.dispose()
    assert await _version_row(url) == head_revision()
    assert await _models_diff(url) == []


async def test_bootstrap_stamps_once_before_upgrading(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folded bootstrap block keeps its one stamp before the upgrade (#759).

    Two consecutive ``if bootstrapped:`` guards read as though the condition
    could change between them, though it is a local that cannot. Their real
    behavior is one stamp of the chosen target, then the upgrade to head; the
    call counts keep the fold from becoming a second stamp or a skipped one.
    """
    await reset_schema(url)
    events: list[tuple[str, str]] = []
    stamps: list[str] = []
    upgrades: list[str] = []
    real_stamp = migrate_module.command.stamp
    real_upgrade = migrate_module.command.upgrade

    def _recording_stamp(config: Config, revision: str, **kwargs: Any) -> None:
        events.append(("stamp", revision))
        stamps.append(revision)
        real_stamp(config, revision, **kwargs)

    def _recording_upgrade(config: Config, revision: str, **kwargs: Any) -> None:
        events.append(("upgrade", revision))
        upgrades.append(revision)
        real_upgrade(config, revision, **kwargs)

    monkeypatch.setattr(migrate_module.command, "stamp", _recording_stamp)
    monkeypatch.setattr(migrate_module.command, "upgrade", _recording_upgrade)

    outcome = await prepare_database(url)

    assert outcome.bootstrapped is True
    # The baseline replay is its own upgrade; the run ends with one head replay.
    assert stamps == [head_revision()]
    assert upgrades[-1] == "head"
    assert upgrades.count("head") == 1
    # The stamp precedes the head upgrade; the two guards are one ordered block.
    assert events.index(("stamp", head_revision())) < events.index(("upgrade", "head"))


async def test_drifted_database_is_refused(url: str) -> None:
    """A schema no revision built and not equal to the models is named (D4)."""
    await reset_schema(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("ALTER TABLE chapters DROP COLUMN title"))
    finally:
        await engine.dispose()

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url)

    message = str(refused.value)
    assert "add_column" in message  # the op that would reconcile the drift
    assert "chapters" in message  # the table the diff is about
    assert "title" in message  # the missing piece itself


# ---------------------------------------------------------------------------
# Pre-convention databases and the baseline revision (CodeRabbit round 1,
# 2026-11-01): the bootstrap normalizes constraint names and stamps the
# baseline, not head
# ---------------------------------------------------------------------------


async def _constraint_names(database_url: str, table: str) -> set[str]:
    """The constraint names one table carries, straight from the catalog."""
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT c.conname FROM pg_constraint AS c "
                    "JOIN pg_class AS cl ON cl.oid = c.conrelid "
                    "JOIN pg_namespace AS n ON n.oid = cl.relnamespace "
                    "WHERE cl.relname = :table AND n.nspname = 'public'"
                ),
                {"table": table},
            )
            return {str(row[0]) for row in rows}
    finally:
        await engine.dispose()


async def _revert_to_pre_convention_names(database_url: str) -> None:
    """Rename constraints back to Postgres's pre-convention defaults.

    A database created from the models before the naming convention landed
    (D9) carries Postgres's own default names — ``users_email_key``,
    ``users_pkey``, ``<table>_<column>_fkey`` — exactly what a real
    0.2.0-era database holds.
    """
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("ALTER TABLE users RENAME CONSTRAINT uq_users_email TO users_email_key")
            )
            await connection.execute(
                text("ALTER TABLE users RENAME CONSTRAINT pk_users TO users_pkey")
            )
            await connection.execute(
                text(
                    "ALTER TABLE chapters RENAME CONSTRAINT fk_chapters_user_id_users "
                    "TO chapters_user_id_fkey"
                )
            )
            await connection.execute(
                text(
                    "ALTER TABLE novels RENAME CONSTRAINT fk_novels_user_id_users "
                    "TO novels_user_id_fkey"
                )
            )
    finally:
        await engine.dispose()


async def test_pre_convention_database_is_carried_to_the_convention_names(url: str) -> None:
    """A pre-convention database bootstraps — its constraint names end canonical.

    The bootstrap's exact audience: a database built from the pre-convention
    models is refused today, because ``compare_metadata`` renders the
    legacy-named unique constraint as remove+add. The bootstrap normalizes
    instead (CodeRabbit round 1, 2026-11-01): uniques through the diff pair,
    PK and FK through the catalog — and the names ARE the convention's
    afterwards, asserted here by catalog query.
    """
    await reset_schema(url)
    user_id = uuid4()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"), {"id": user_id}
            )
    finally:
        await engine.dispose()
    await _revert_to_pre_convention_names(url)

    outcome = await prepare_database(url, backup=False)

    assert outcome.from_revision is None
    assert outcome.bootstrapped is True
    assert outcome.to_revision == head_revision()
    # The renames carried no data: the seeded user survives.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            users: int | None = await connection.scalar(text("SELECT count(*) FROM users"))
            assert users == 1
    finally:
        await engine.dispose()
    users_names = await _constraint_names(url, "users")
    assert {"uq_users_email", "pk_users"} <= users_names
    assert not {"users_email_key", "users_pkey"} & users_names
    chapters_names = await _constraint_names(url, "chapters")
    assert "fk_chapters_user_id_users" in chapters_names
    assert "chapters_user_id_fkey" not in chapters_names
    novels_names = await _constraint_names(url, "novels")
    assert "fk_novels_user_id_users" in novels_names
    assert "novels_user_id_fkey" not in novels_names
    assert await _models_diff(url) == []  # nothing but the names was touched
    assert await _version_row(url) == head_revision()


async def test_drifted_pre_convention_database_is_still_refused(url: str) -> None:
    """The normalization is not an amnesty: real drift still refuses, by name.

    Legacy constraint names on top of a dropped column must not end in a
    stamp — the bootstrap normalizes the names, then refuses the drift it
    still sees.
    """
    await reset_schema(url)
    await _revert_to_pre_convention_names(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("ALTER TABLE chapters DROP COLUMN title"))
    finally:
        await engine.dispose()

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup=False)

    message = str(refused.value)
    assert "add_column" in message
    assert "chapters" in message
    assert "title" in message


def _probe_history(tmp_path: Path, revision_id: str, upgrade: str) -> Config:
    """A copied history with one probe revision on top of its head.

    The probe stands in for the next revision a real history grows: the
    repo's own ``versions/`` directory stays untouched, and the returned
    ``Config`` aims at the copy so a test can put head beyond the database
    it drives.
    """
    probe_migrations = tmp_path / "migrations"
    shutil.copytree(Path(__file__).parent.parent / "migrations", probe_migrations)
    head = head_revision()
    (probe_migrations / "versions" / f"{revision_id}_probe.py").write_text(
        f'"""probe\n'
        f"\n"
        f"Revision ID: {revision_id}\n"
        f"Revises: {head}\n"
        f"Create Date: 2026-11-01\n"
        f"\n"
        f'"""\n'
        f"\n"
        f"import sqlalchemy as sa\n"
        f"from alembic import op\n"
        f"\n"
        f'revision: str = "{revision_id}"\n'
        f'down_revision: str | None = "{head}"\n'
        f"branch_labels: str | None = None\n"
        f"depends_on: str | None = None\n"
        f"\n"
        f"\n"
        f"def upgrade() -> None:\n"
        f"{upgrade}\n"
        f"\n"
        f"\n"
        f"def downgrade() -> None:\n"
        f"    pass\n",
        encoding="utf-8",
    )
    probe_config = default_config()
    probe_config.set_main_option("script_location", str(probe_migrations))
    return probe_config


async def test_unversioned_database_is_stamped_at_the_baseline_revision(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An old unversioned database is stamped at the BASELINE revision, not head (D4).

    The bootstrap's first comparison target is the baseline revision's
    replayed schema — a database that never had a history matches the
    release schema it shipped with, not head's models. One probe revision
    on top of the history makes the difference observable: the database is
    stamped at the baseline and upgraded through everything above it (the
    real post-baseline revision, then the probe — its column exists
    afterwards); stamping at head would have skipped the replay entirely.
    This is also the dump-on-versioned-behind coverage (D5): a
    pending upgrade on a table-bearing database takes the restorable copy
    first.
    """
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    probe_id = "5ea50f00d000"
    probe_config = _probe_history(
        tmp_path,
        probe_id,
        '    op.add_column("chapters", sa.Column("probe", sa.Text(), nullable=True))',
    )

    await drop_every_table(url)
    await _load_snapshot(url, SNAPSHOT)
    novel_id, chapter_id, title, body = await _seed_prose(url)

    outcome = await prepare_database(url, backup=True, backup_dir=tmp_path, config=probe_config)

    assert outcome.from_revision is None
    assert outcome.bootstrapped is True
    assert outcome.to_revision == probe_id  # this history's head, not the repo's
    assert await _version_row(url) == probe_id
    # Stamped at the baseline: the probe revision was really applied on top
    # of it — a stamp at head would have skipped it and left no column.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            probe_values: int | None = await connection.scalar(
                text("SELECT count(*) FROM chapters WHERE probe IS NOT NULL")
            )
            # The replay carries the prose onto the wrapped scene and retires
            # chapters.body (the scene step + the body drop, W4 §5): the far
            # side reads it from the scene, byte-identical.
            scene_body: str | None = await connection.scalar(
                text("SELECT body FROM scenes WHERE chapter_id = :id"), {"id": chapter_id}
            )
            novel_title: str | None = await connection.scalar(
                text("SELECT title FROM novels WHERE id = :id"), {"id": novel_id}
            )
    finally:
        await engine.dispose()
    assert probe_values == 0  # the column exists, every value null — the add ran
    assert scene_body is not None and scene_body.encode("utf-8") == body.encode("utf-8")
    assert novel_title == title
    # The restorable copy (D5): pending revisions and tables — the dump ran.
    assert outcome.backup is not None
    assert outcome.backup.parent == tmp_path
    assert outcome.backup.read_bytes()[:5] == b"PGDMP"
    # The scratch database the comparison replayed the baseline on is gone —
    # the name is derived from the target database, so this is its own.
    scratch = migrate_module._scratch_database_name(url)  # pyright: ignore[reportPrivateUsage]
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            leftovers: int | None = await connection.scalar(
                text("SELECT count(*) FROM pg_database WHERE datname = :name"), {"name": scratch}
            )
            assert leftovers == 0
    finally:
        await engine.dispose()


async def test_models_built_database_is_stamped_at_head(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A models-built database stamps at HEAD when the history has moved on (D4).

    The second real population of an unversioned database: built from the
    models at head (``reset_schema``, the API suite's client fixture, any
    ``create_all``). Against a history whose head is beyond the baseline it
    equals head's models, not the baseline replay — the stamp goes to head,
    and the upgrade afterwards has nothing to apply. Branch 1 — the
    0.2.0-era database, stamped at the baseline and upgraded — is the test
    above; the order of the two comparisons is what separates the eras.
    """
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "skip")
    probe_id = "5ea50f00d001"
    probe_config = _probe_history(
        tmp_path,
        probe_id,
        "    op.create_table(\n"
        '        "probe_table",\n'
        '        sa.Column("id", sa.Uuid(), nullable=False),\n'
        '        sa.PrimaryKeyConstraint("id", name=op.f("pk_probe_table")),\n'
        "    )",
    )
    await reset_schema(url)

    # The probe revision ships together with its model change: the
    # probe-head models' ``create_all`` produces exactly the real models
    # plus this table. The model registers on the shared Base for this test
    # only — removed again below, so no other test's comparison sees it.
    from app.kernel.db.base import Base

    try:
        from sqlalchemy.orm import Mapped, mapped_column

        class Probe(Base):
            """The probe revision's table, as the probe-head models declare it."""

            __tablename__ = "probe_table"

            id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)

        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(
                    lambda sync_connection: cast("Table", Probe.__table__).create(sync_connection)
                )
        finally:
            await engine.dispose()

        outcome = await prepare_database(url, backup=False, config=probe_config)

        assert outcome.from_revision is None
        assert outcome.bootstrapped is True
        # Stamped at head: the version row is the probe revision and the
        # upgrade afterwards had nothing to apply — a stamp at the baseline
        # would have replayed the probe onto an existing table and failed.
        assert await _version_row(url) == probe_id
        assert await _models_diff(url) == []  # no DDL happened: still the models'
    finally:
        Base.metadata.remove(Base.metadata.tables["probe_table"])
        await drop_every_table(url)


def test_scratch_database_name_is_derived_per_target() -> None:
    """The bootstrap's scratch name derives from the target database.

    Advisory locks are per-database, not cluster-wide: two bootstraps
    against different databases of one server do not serialise against
    each other, so a shared fixed scratch name would race its own
    drop/create. Same target → same name (a crashed run's leftover is
    found and pre-dropped again); different targets → different names;
    bounded under Postgres's 63-byte identifier limit.
    """
    one = "postgresql+asyncpg://narrare:narrare@localhost:5433/one"
    two = "postgresql+asyncpg://narrare:narrare@localhost:5433/two"
    name_for = migrate_module._scratch_database_name  # pyright: ignore[reportPrivateUsage]
    assert name_for(one) == name_for(one)
    assert name_for(one) != name_for(two)
    # A connection option such as TLS changes only how the target is reached,
    # not which target the scratch belongs to.
    assert name_for(f"{one}?ssl=require") == name_for(one)
    assert name_for(f"{one}?sslmode=verify-full") == name_for(one)
    # Different hosts still map to different assignments.
    other_host = "postgresql+asyncpg://narrare:narrare@db.example:5433/one"
    assert name_for(other_host) != name_for(one)
    for target in (one, two):
        name = name_for(target)
        assert len(name.encode()) <= 63
        assert name.startswith("narrare_baseline_")


def test_sidecar_urls_keep_query_options_and_encoded_credentials() -> None:
    """The bootstrap's admin and scratch URLs survive rebuilds with ``make_url``.

    The old ``rsplit("/", 1)[0]`` string surgery worked only for the plain
    ``scheme://user:pass@host/db`` shape: a query option such as
    ``sslmode=require`` was dropped, and a server reachable only with it
    became unreachable for the scratch replay and its cleanup. The rebuild
    keeps the credentials (encoded form included) and the query, changing
    only the database name.
    """
    target = "postgresql+asyncpg://u:p%40x@h:5432/db?sslmode=require"
    sidecar = migrate_module._sidecar_url  # pyright: ignore[reportPrivateUsage]
    scratch_name = migrate_module._scratch_database_name(target)  # pyright: ignore[reportPrivateUsage]
    admin = make_url(sidecar(target, "postgres"))
    scratch = make_url(sidecar(target, scratch_name))
    assert admin.render_as_string(hide_password=False) == (
        "postgresql+asyncpg://u:p%40x@h:5432/postgres?sslmode=require"
    )
    assert scratch.render_as_string(hide_password=False) == (
        f"postgresql+asyncpg://u:p%40x@h:5432/{scratch_name}?sslmode=require"
    )


def test_asyncpg_ssl_option_is_translated_for_libpq(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """asyncpg's ``ssl`` reaches pg_dump as libpq's ``sslmode`` (CodeRabbit round 3).

    A URL with ``?ssl=require`` reached pg_dump unchanged; libpq rejects the
    unknown parameter, the dump failed, and a populated database behind head
    was never upgraded. The value vocabulary is shared (require, prefer,
    disable, verify-ca, verify-full) — the key is the only difference: an
    ``ssl`` becomes ``sslmode``, an ``sslmode`` already present stays
    untouched (and the ``ssl`` key goes, so no parameter is sent twice).
    """
    monkeypatch.delenv("NARRE_BACKUP_COMMAND", raising=False)
    dump = tmp_path / "dump.dump"

    translated = backup_command("postgresql+asyncpg://u:p%40x@h:5432/db?ssl=require", dump)
    assert "sslmode=require" in translated[-1]  # the URL pg_dump is handed
    assert "ssl=" not in translated[-1]  # asyncpg's spelling is gone
    assert "p%40x" not in " ".join(translated)  # the password stays out of argv
    assert (
        backup_module.backup_environment(  # pyright: ignore[reportPrivateUsage]
            "postgresql+asyncpg://u:p%40x@h:5432/db?ssl=require"
        )["PGPASSWORD"]
        == "p@x"
    )

    already_libpq = backup_command("postgresql+asyncpg://u:p%40x@h:5432/db?sslmode=require", dump)
    assert already_libpq[-1] == "postgresql://u@h:5432/db?sslmode=require"

    libpq_url = backup_module._libpq_url  # pyright: ignore[reportPrivateUsage]
    both = libpq_url("postgresql+asyncpg://u:p@h/db?ssl=require&sslmode=verify-full")
    assert both == "postgresql://u@h/db?sslmode=verify-full"  # sslmode wins, ssl gone

    # asyncpg also takes the booleans libpq's sslmode rejects: true is
    # "encrypt, don't verify" — require; false is off — disable.
    assert libpq_url("postgresql+asyncpg://u:p@h/db?ssl=true") == (
        "postgresql://u@h/db?sslmode=require"
    )
    assert libpq_url("postgresql+asyncpg://u:p@h/db?ssl=false") == (
        "postgresql://u@h/db?sslmode=disable"
    )


def test_percent_encoded_query_values_survive_the_libpq_translation() -> None:
    """A percent-encoded query value reaches pg_dump with ``%XX`` intact (round 3, fix 2).

    ``render_as_string`` re-encodes query values with ``quote_plus``: a
    space comes back as ``+``, and libpq does not decode ``+`` in a query
    value — ``options=-c%20search_path%3Dpublic``, a DSN asyncpg accepts,
    reached pg_dump as ``options=-c+search_path…`` and died on an
    ``unrecognized configuration parameter "+search_path"``. The query is
    rendered with ``quote``'s ``%XX`` semantics instead.
    """
    libpq_url = backup_module._libpq_url  # pyright: ignore[reportPrivateUsage]
    options = libpq_url("postgresql+asyncpg://u:p@h/db?options=-c%20search_path%3Dpublic")
    assert options == "postgresql://u@h/db?options=-c%20search_path%3Dpublic"
    app_name = libpq_url("postgresql+asyncpg://u:p@h/db?application_name=Narrare%20App")
    assert app_name == "postgresql://u@h/db?application_name=Narrare%20App"


def test_backup_command_template_gets_the_same_url_translation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``NARRE_BACKUP_COMMAND`` template's ``{url}`` is translated like the default's.

    The template form promises the same libpq-speakable URL the default
    argv gets — the compose deployment is the template's real user, and it
    speaks libpq.
    """
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "pg_dump --format=custom --file {file} {url}")
    command_line = backup_command(
        "postgresql+asyncpg://u:p@h/db?ssl=require", tmp_path / "dump.dump"
    )
    assert command_line[-1] == "postgresql://u@h/db?sslmode=require"
    assert "p@" not in " ".join(command_line)


def test_percent_encoded_url_survives_the_config_parser_round_trip() -> None:
    """A percent in the URL (an encoded password) survives the ConfigParser.

    ``set_main_option`` is ConfigParser's: its interpolation reads ``%`` as
    the escape character, so the URL must be escaped on write — alembic
    unescapes on read. Unescaped, ``n%40rrare`` dies with a plain
    ``ValueError: invalid interpolation syntax`` the moment the option is
    set. The offline upgrade runs ``env.py`` without a database; the head data
    revision then explicitly refuses offline mode.
    """
    encoded = "postgresql+asyncpg://narrare:n%40rrare@localhost:5433/narrare_v2_migrations"
    config = alembic_config(encoded)
    with pytest.raises(RuntimeError, match="is a data migration and requires an online connection"):
        command.upgrade(config, "head", sql=True)
    assert config.get_main_option("sqlalchemy.url") == encoded


async def test_database_ahead_of_the_app_is_refused(url: str) -> None:
    """A revision outside this app's history names both versions (D6)."""
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("UPDATE alembic_version SET version_num = 'zzzz'"))
    finally:
        await engine.dispose()

    head = head_revision()
    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url)

    message = str(refused.value)
    assert "zzzz" in message  # what the database says
    assert head in message  # what this app knows


# ---------------------------------------------------------------------------
# The failure paths (D5, review focus 3 and 5): the lock, the pre-migration
# dump, and a run that must migrate nothing
# ---------------------------------------------------------------------------


class _WithSQLState(Exception):  # noqa: N818  a stand-in for the dialect's wrapped error
    """A stand-in for the dialect's wrapped error, carrying its SQLSTATE."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


class _FetchedRows:
    """The version-table read's result: the seam uses ``fetchall`` only."""

    def __init__(self, rows: list[tuple[str, ...]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple[str, ...]]:
        return self._rows


class _VersionTableConnection:
    """A fake connection for ``current_revision``'s two reads.

    ``scalar`` answers the catalog pre-check and ``execute`` the version-table
    read — the second is reached only when the first says the table exists.
    Every statement is recorded, so a test can prove the version-table read
    never ran at all.
    """

    def __init__(
        self,
        *,
        version_table: bool,
        rows: list[tuple[str, ...]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.version_table = version_table
        self._rows = rows if rows is not None else []
        self._error = error
        self.statements: list[str] = []

    async def scalar(self, statement: object) -> bool:
        self.statements.append(str(statement))
        return self.version_table

    def begin_nested(self) -> _VersionTableConnection:
        return self

    async def __aenter__(self) -> _VersionTableConnection:
        return self

    async def __aexit__(self, *_args: object) -> bool:
        return False

    async def execute(self, statement: object) -> _FetchedRows:
        self.statements.append(str(statement))
        if self._error is not None:
            raise self._error
        return _FetchedRows(self._rows)


async def test_extension_privilege_failure_is_refused(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A role without CREATE EXTENSION is refused with the platform's way out (D7)."""

    async def _no_rights(_database_url: str) -> None:
        raise RuntimeError("permission denied to create extension") from _WithSQLState("42501")

    monkeypatch.setattr("app.kernel.db.bootstrap.ensure_extensions", _no_rights)

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup=False)

    assert "create extensions" in str(refused.value)  # the sentence, complete


def test_extension_refusal_names_every_missing_extension() -> None:
    sentence = migrate_module.extension_refusal(["vector", "unaccent"])
    assert "'vector'" in sentence and "'unaccent'" in sentence
    assert "pg_trgm" not in sentence  # only what is missing, not the whole list
    assert "pgvector" in sentence  # and what to do about it
    # One missing extension is an "it", several a "them"; the sentence is read
    # by an operator, and the pronoun is the only part that knows the count.
    assert "create them" in sentence
    assert "create it" in migrate_module.extension_refusal(["vector"])


def test_missing_extensions_keeps_the_required_order() -> None:
    """The refusal reads in the schema's order, not the catalog's."""
    assert migrate_module.missing_extensions({"pg_trgm"}) == ["vector", "unaccent"]
    assert migrate_module.missing_extensions(set(migrate_module.REQUIRED_EXTENSIONS)) == []


async def test_unreachable_database_surfaces_unchanged(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure that is not a privilege problem surfaces as itself, not a refusal."""

    async def _down(_database_url: str) -> None:
        raise ConnectionError("could not connect")

    monkeypatch.setattr("app.kernel.db.bootstrap.ensure_extensions", _down)

    with pytest.raises(ConnectionError):
        await prepare_database(url, backup=False)


async def test_current_revision_skips_select_when_version_table_is_absent() -> None:
    """No version table means None without the statement the server would log."""
    connection = _VersionTableConnection(version_table=False)

    assert await current_revision(cast("AsyncConnection", connection)) is None

    assert not any(
        "SELECT version_num FROM alembic_version" in statement
        for statement in connection.statements
    )
    # The catalog answered with exactly the mandated statement, whitespace aside.
    catalog = [statement for statement in connection.statements if "pg_tables" in statement]
    assert len(catalog) == 1
    expected = (
        "SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' "
        "AND tablename = 'alembic_version')"
    )
    assert " ".join(catalog[0].split()) == " ".join(expected.split())


async def test_current_revision_refuses_an_existing_empty_version_table() -> None:
    """A real version table with no row is the refusal, not a silent None."""
    connection = _VersionTableConnection(version_table=True, rows=[])

    with pytest.raises(MigrationRefused, match="holds 0 revisions"):
        await current_revision(cast("AsyncConnection", connection))


async def test_current_revision_refuses_an_empty_version_table_on_a_real_database(
    url: str,
) -> None:
    """The real catalog and a real empty version table produce the same refusal."""
    await reset_schema(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
            )
        async with engine.connect() as connection:
            with pytest.raises(MigrationRefused, match="holds 0 revisions"):
                await current_revision(connection)
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        await engine.dispose()


async def test_current_revision_returns_none_when_version_table_disappears() -> None:
    """The catalog can say yes and the table still be gone: 42P01 stays tolerated."""
    cause = _WithSQLState(UNDEFINED_TABLE)
    error = ProgrammingError("SELECT version_num FROM alembic_version", {}, cause)
    error.__cause__ = cause
    connection = _VersionTableConnection(version_table=True, error=error)

    assert await current_revision(cast("AsyncConnection", connection)) is None


async def test_current_revision_reraises_other_programming_errors() -> None:
    """A ProgrammingError that is not undefined-table raises — it is not None."""
    cause = _WithSQLState("42601")  # syntax error: a failure, not an empty history
    error = ProgrammingError("SELECT version_num FROM alembic_version", {}, cause)
    error.__cause__ = cause
    connection = _VersionTableConnection(version_table=True, error=error)

    with pytest.raises(ProgrammingError):
        await current_revision(cast("AsyncConnection", connection))


async def test_current_revision_reads_no_version_table_on_a_models_built_database(
    url: str,
) -> None:
    """``reset_schema`` builds no version table; the read stays off it (#1040).

    The direct call, not ``prepare_database``: the statement log then holds
    only what the read itself issues.
    """
    await reset_schema(url)
    engine = create_async_engine(url)
    captured: list[str] = []

    def _record(
        conn: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        captured.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _record)
    try:
        async with engine.connect() as connection:
            assert await current_revision(connection) is None
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _record)
        await engine.dispose()

    assert not any("SELECT version_num FROM alembic_version" in statement for statement in captured)
    assert any("pg_tables" in statement for statement in captured)  # the catalog answered


async def test_two_version_rows_are_refused(url: str) -> None:
    """Two heads in the version table are refused — either alone would hide the other."""
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("INSERT INTO alembic_version VALUES ('ffff')"))
    finally:
        await engine.dispose()

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup=False)

    message = str(refused.value)
    assert "exactly one" in message  # the count, not the unknown-revision wording
    assert head_revision() in message and "ffff" in message  # both rows, named


def _pg_toolchain_refusal(
    server_version: str,
    tool_paths: dict[str, str | None],
    version_outputs: dict[str, str],
) -> str | None:
    """Return the refusal for a missing or wrong-major pg toolchain, else None."""
    server_major = server_version.split(".")[0]
    missing = [name for name, path in tool_paths.items() if path is None]
    if missing:
        return (
            f"{' and '.join(missing)} missing from PATH; server is {server_version} "
            f"(major {server_major}) — install postgresql-client-{server_major} or "
            "prepend its bin directory to PATH (CI uses /usr/lib/postgresql/19/bin)"
        )

    mismatched: list[str] = []
    for name, path in tool_paths.items():
        version_output = version_outputs[name]
        match = re.search(r"(\d+)", version_output)
        if match is None or int(match.group(1)) != int(server_major):
            mismatched.append(
                f"{name} at {path}: {version_output or 'unparsable --version output'}"
            )
    if not mismatched:
        return None
    return (
        "pg toolchain does not match server major: "
        + "; ".join(mismatched)
        + f"; server_version={server_version} (expected major {server_major}). "
        f"Install postgresql-client-{server_major} or prepend its bin directory to PATH "
        "(CI uses /usr/lib/postgresql/19/bin)"
    )


async def _tool_version(name: str) -> str:
    """The real tool's own ``--version`` output, read off the loop.

    The file's one ``--version`` probe: the check's versions dict and the
    tests' independent expectations both read it, so a probe-shape change
    happens in one place.
    """
    path = shutil.which(name)
    assert path is not None
    return (
        await asyncio.to_thread(  # fixed argv, resolved path
            subprocess.run,
            [path, "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
    ).stdout.strip()


async def _require_matching_pg_toolchain(database_url: str) -> None:
    """Require pg_dump and pg_restore on PATH at the server's major version.

    Both tools must match the server's major version, not merely exist: a
    wrong-major pg_dump passes `which()` and dies only at runtime (#491). On
    the green path it prints one provenance line — server version and major,
    each tool's resolved path and version — so a red dump test names the pair
    that ran.
    """
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            server_version = str(await connection.scalar(text("SHOW server_version")))
    finally:
        await engine.dispose()

    paths = {name: shutil.which(name) for name in ("pg_dump", "pg_restore")}
    versions: dict[str, str] = {}
    if all(path is not None for path in paths.values()):
        for name in paths:
            versions[name] = await _tool_version(name)
    refusal = _pg_toolchain_refusal(server_version, paths, versions)
    if refusal is not None:
        pytest.fail(refusal)
    # One provenance line on the green path: which server and which pair ran.
    print(
        f"pg toolchain: server_version={server_version} (major {server_version.split('.')[0]})"
        + "".join(f"; {name} at {path}: {versions[name]}" for name, path in paths.items())
    )


def test_wrong_major_toolchain_refusal_names_tools_versions_and_fix() -> None:
    """A wrong-major toolchain refusal carries paths, versions, server major and fix."""
    message = _pg_toolchain_refusal(
        "19.1",
        {
            "pg_dump": "/usr/lib/postgresql/17/bin/pg_dump",
            "pg_restore": "/usr/lib/postgresql/17/bin/pg_restore",
        },
        {
            "pg_dump": "pg_dump (PostgreSQL) 17.10",
            "pg_restore": "pg_restore (PostgreSQL) 17.10",
        },
    )
    assert message is not None
    assert "/usr/lib/postgresql/17/bin/pg_dump" in message
    assert "/usr/lib/postgresql/17/bin/pg_restore" in message
    assert "17.10" in message
    assert "server_version=19.1" in message
    assert "expected major 19" in message
    assert "postgresql-client-19" in message
    assert "/usr/lib/postgresql/19/bin" in message


def test_missing_toolchain_refusal_names_server_major_and_fix() -> None:
    """Missing tools fail with the server major and install hint, never a skip."""
    message = _pg_toolchain_refusal(
        "19.1",
        {"pg_dump": None, "pg_restore": None},
        {},
    )
    assert message is not None
    assert "pg_dump and pg_restore missing from PATH" in message
    assert "server is 19.1 (major 19)" in message
    assert "postgresql-client-19" in message
    assert "/usr/lib/postgresql/19/bin" in message


def test_matching_toolchain_has_no_refusal() -> None:
    """Tools at the server major pass the pure comparison."""
    assert (
        _pg_toolchain_refusal(
            "19.1",
            {
                "pg_dump": "/usr/lib/postgresql/19/bin/pg_dump",
                "pg_restore": "/usr/lib/postgresql/19/bin/pg_restore",
            },
            {
                "pg_dump": "pg_dump (PostgreSQL) 19.1",
                "pg_restore": "pg_restore (PostgreSQL) 19.1",
            },
        )
        is None
    )


async def test_toolchain_provenance_names_the_real_server_and_pair(
    url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The green path prints one line naming the real server and the real pair (P1)."""
    await _require_matching_pg_toolchain(url)
    line = capsys.readouterr().out.strip()
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            server_version = str(await connection.scalar(text("SHOW server_version")))
    finally:
        await engine.dispose()
    assert "\n" not in line  # one line
    assert f"server_version={server_version} (major {server_version.split('.')[0]})" in line
    for name in ("pg_dump", "pg_restore"):
        assert f"{name} at {shutil.which(name)}: {await _tool_version(name)}" in line
    with capsys.disabled():
        # The helper's print above is captured and consumed by the
        # assertions, so this single re-print is what the -rA evidence run
        # reads: the provenance line appears in its log exactly once.
        print(line)


async def test_real_wrong_major_toolchain_is_refused_before_the_dump(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server reporting another major is refused before any dump runs (N1).

    Only the version response varies: the tools, their --version output and
    the dump step are real (the mixed-major precedent in test_roles.py). The
    fake major is derived from the real probes' majors — one above the higher
    of the two installed clients — so no installed pair can ever match it and
    the refusal fires whatever is on PATH. The check must refuse here — a
    dump after it would prove the refusal dead.
    """
    dumps = tmp_path / "dumps"
    dumps.mkdir()
    tool_majors: list[int] = []
    for name in ("pg_dump", "pg_restore"):
        match = re.search(r"(\d+)", await _tool_version(name))
        assert match is not None  # the same first-number parse the refusal applies
        tool_majors.append(int(match.group(1)))
    fake_major = max(tool_majors) + 1
    fake_server_version = f"{fake_major}.4"
    original_scalar = AsyncConnection.scalar

    async def report_wrong_major(
        connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        if str(statement) == "SHOW server_version":
            return fake_server_version
        return await original_scalar(connection, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncConnection, "scalar", report_wrong_major)
    dumped: list[str] = []

    async def check_then_dump() -> None:
        await _require_matching_pg_toolchain(url)
        dump = await dump_database(url, dumps)
        dumped.append(str(dump))

    with pytest.raises(pytest.fail.Exception) as refused:
        await check_then_dump()
    message = str(refused.value)
    assert "pg toolchain does not match server major" in message
    assert f"server_version={fake_server_version} (expected major {fake_major})" in message
    for name in ("pg_dump", "pg_restore"):
        assert f"{name} at {shutil.which(name)}: {await _tool_version(name)}" in message
    assert dumped == []  # the refusal stands before the dump
    assert await _listed(dumps) == []  # no PGDMP artefact


async def test_missing_toolchain_pair_on_the_real_path_refuses_with_server_major(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No pg tools on PATH refuses with the server major before any tool run (N3)."""
    real_which = shutil.which

    def which_without_pg(name: str) -> str | None:
        return None if name in ("pg_dump", "pg_restore") else real_which(name)

    monkeypatch.setattr(shutil, "which", which_without_pg)
    with pytest.raises(pytest.fail.Exception) as refused:
        await _require_matching_pg_toolchain(url)
    message = str(refused.value)
    assert "pg_dump and pg_restore missing from PATH" in message
    assert "major 19" in message  # the real server's major, never a skip
    assert "postgresql-client-19" in message


async def _restore_proof(
    database_url: str, novel_id: Any, chapter_id: Any, provider_id: Any
) -> dict[str, Any]:
    """Read the prose, provider ciphertext and revision a dump must carry."""
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            revision: str | None = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            novel_title: str | None = await connection.scalar(
                text("SELECT title FROM novels WHERE id = :id"), {"id": novel_id}
            )
            chapter_title: str | None = await connection.scalar(
                text("SELECT title FROM chapters WHERE id = :id AND novel_id = :novel_id"),
                {"id": chapter_id, "novel_id": novel_id},
            )
            scene_bodies = list(
                (
                    await connection.execute(
                        text("SELECT body FROM scenes WHERE chapter_id = :id ORDER BY position"),
                        {"id": chapter_id},
                    )
                )
                .scalars()
                .all()
            )
            api_key: str | None = await connection.scalar(
                text("SELECT api_key FROM llm_providers WHERE id = :id"), {"id": provider_id}
            )
    finally:
        await engine.dispose()
    return {
        "revision": revision,
        "novel_title": novel_title,
        "chapter_title": chapter_title,
        "scene_bodies": scene_bodies,
        "api_key": api_key,
    }


async def test_dump_and_restore_round_trip(url: str, tmp_path: Path) -> None:
    """The toolchain itself: a seeded novel survives dump and restore (D5).

    The repository's own snapshot and support restores need pg_dump and
    pg_restore; a missing binary is an install with a named package, never
    a skip.
    """
    await _require_matching_pg_toolchain(url)

    await reset_schema(url)
    novel_id, _chapter_id, title, _body = await _seed_prose_on_scenes(url)

    dump = await dump_database(url, tmp_path)
    assert dump.read_bytes()[:5] == b"PGDMP"

    # The round trip: a fresh scratch database on the same server, restored
    # from the dump, holds the seeded novel — title byte-identical, umlauts
    # and all. pg_restore speaks plain postgresql://; the engines keep the
    # +asyncpg URL they were given. The scratch name is per run: a shared one
    # would let two concurrent runs drop each other's restore mid-test, and
    # ensure_database marks it so a run that died mid-restore leaves litter
    # the next run's sweep reclaims — not a permanent name on the server.
    parsed_url = make_url(url)
    server_sync = (
        parsed_url._replace(password=None)  # pyright: ignore[reportPrivateUsage]
        .render_as_string(hide_password=False)
        .replace("+asyncpg", "")
        .rsplit("/", 1)[0]
    )
    server = url.rsplit("/", 1)[0]
    # The name and its marker come from the sync helpers; this is an async
    # test, so they run where no loop is already running.
    scratch = await asyncio.to_thread(testsupport.test_database, "narrare_v2_migrations_roundtrip")
    await asyncio.to_thread(testsupport.ensure_database, scratch)
    primary_error: BaseException | None = None
    try:
        # The toolchain under test, fixed argv.
        restore = await asyncio.to_thread(
            subprocess.run,
            ["pg_restore", "--no-owner", "--dbname", f"{server_sync}/{scratch}", str(dump)],
            capture_output=True,
            check=False,
            env={**environ, "PGPASSWORD": parsed_url.password or ""},
        )
        assert restore.returncode == 0, restore.stderr.decode(errors="replace")

        engine = create_async_engine(f"{server}/{scratch}")
        try:
            async with engine.connect() as connection:
                restored: str | None = await connection.scalar(
                    text("SELECT title FROM novels WHERE id = :id"), {"id": novel_id}
                )
                assert restored == title
        finally:
            await engine.dispose()
    except BaseException as error:
        primary_error = error
        raise
    finally:
        # Whatever went wrong above, the scratch database does not outlive the
        # test; drop through the guarded owner primitive and keep the primary
        # error visible if cleanup also fails.
        _finish_cleanup(await _cleanup_run_databases([scratch]), primary_error)


REFERENCE_PREVIOUS = "ff57b3d53f67"
REFERENCE_TARGET = "dd4b8de714ac"
"""The historical pair: the merge of both parents before the series-scope step."""


@pytest.fixture(scope="session")
def synthetic_secret_key() -> str:
    """One synthetic Fernet key for this test run: never a real secret."""
    return Fernet.generate_key().decode()


def _history_config_through(tmp_path: Path, target: str) -> Config:
    """A copied history pruned to one head: the fixed reference target.

    A future migration on main adds a descendant of the reference target; the
    fixed-pair proof must keep running on the original history while the
    separate current-head proof follows whatever main has become.
    """
    copied = tmp_path / "migrations_fixed"
    shutil.copytree(
        Path(__file__).parent.parent / "migrations",
        copied,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    config = default_config()
    config.set_main_option("script_location", str(copied))
    script = ScriptDirectory.from_config(config)
    ancestors = {revision.revision for revision in script.walk_revisions("base", target)}
    assert target in ancestors
    for revision in script.walk_revisions():
        if revision.revision not in ancestors:
            Path(revision.path).unlink()
    assert head_revision(config) == target
    return config


VERIFY_RESTORE = (
    Path(__file__).resolve().parents[4]
    / ".github"
    / "actions"
    / "container-upgrade"
    / "verify_restore.py"
)


def _require_separate_run_databases(source_url: str, *targets: str) -> None:
    """Refuse attached or aliased scratch databases before any destructive step."""
    testsupport.require_unattached("the upgrade restore proof")
    source_database = make_url(source_url).database
    if not source_database:
        raise RuntimeError("the upgrade restore proof needs a named source database")
    if any(not name for name in targets):
        raise RuntimeError("the upgrade restore proof requires named scratch targets")
    names = [source_database, *targets]
    if len(set(names)) != len(names) or not all(
        testsupport.is_run_database(name) for name in names
    ):
        raise RuntimeError(
            "the upgrade restore proof requires distinct run-owned scratch databases: "
            f"source {source_database!r}, targets {list(targets)!r}"
        )


def _helper_env(database_url: str, secret_key: str) -> dict[str, str]:
    parsed = make_url(database_url)
    env = dict(environ)
    env.update(
        {
            "PGHOST": parsed.host or "",
            "PGPORT": str(parsed.port or 5432),
            "PGUSER": parsed.username or "",
            "PGPASSWORD": parsed.password or "",
            "NARRE_SECRET_KEY": secret_key,
        }
    )
    return env


def _run_verify_restore(
    arguments: list[str],
    *,
    database_url: str,
    secret_key: str,
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = _helper_env(database_url, secret_key)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(  # noqa: S603  fixed argv, trusted helper script
        [sys.executable, str(VERIFY_RESTORE), *arguments],
        capture_output=True,
        input=stdin,
        text=True,
        check=False,
        env=env,
        cwd=cwd,
    )


async def _fresh_database(name: str) -> None:
    await asyncio.to_thread(testsupport.drop_database, name)
    await asyncio.to_thread(testsupport.ensure_database, name)


async def _cleanup_run_databases(names: list[str]) -> list[Exception]:
    """Drop active run databases, skipping names no longer actively registered."""
    cleanup_errors: list[Exception] = []
    for name in names:
        if not testsupport.is_run_database(name):
            continue
        try:
            await asyncio.to_thread(testsupport.drop_database, name)
        except Exception as error:
            cleanup_errors.append(error)
    return cleanup_errors


def _finish_cleanup(cleanup_errors: list[Exception], primary_error: BaseException | None) -> None:
    """Keep a primary failure visible and still surface every cleanup failure."""
    if not cleanup_errors:
        return
    if primary_error is not None:
        for cleanup_error in cleanup_errors:
            primary_error.add_note(f"cleanup failed: {cleanup_error!r}")
        return
    if len(cleanup_errors) == 1:
        raise cleanup_errors[0]
    raise ExceptionGroup("migration test cleanup failed", cleanup_errors)


async def test_cleanup_run_databases_skips_inactive_and_preserves_primary_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inactive = await asyncio.to_thread(
        testsupport.test_database, f"narrare_v2_cleanup_inactive_{uuid4().hex[:8]}"
    )
    await asyncio.to_thread(testsupport.ensure_database, inactive)
    active: str | None = None
    try:
        await asyncio.to_thread(testsupport.drop_database, inactive)
        assert testsupport.is_run_database(inactive) is False

        active = await asyncio.to_thread(
            testsupport.test_database, f"narrare_v2_cleanup_active_{uuid4().hex[:8]}"
        )
        await asyncio.to_thread(testsupport.ensure_database, active)
        primary = RuntimeError("recreate failed after drop")
        cleanup_errors = await _cleanup_run_databases([inactive, active])
        assert cleanup_errors == []
        assert testsupport.is_run_database(active) is False
        _finish_cleanup(cleanup_errors, primary)
        assert getattr(primary, "__notes__", []) == []
    finally:
        for name in (inactive, active):
            if name is not None and testsupport.is_run_database(name):
                await asyncio.to_thread(testsupport.drop_database, name)

    first = await asyncio.to_thread(
        testsupport.test_database, f"narrare_v2_cleanup_first_{uuid4().hex[:8]}"
    )
    second = await asyncio.to_thread(
        testsupport.test_database, f"narrare_v2_cleanup_second_{uuid4().hex[:8]}"
    )
    original = testsupport.drop_database
    await asyncio.to_thread(testsupport.ensure_database, first)
    try:
        await asyncio.to_thread(testsupport.ensure_database, second)

        def fail_first(name: str) -> None:
            if name == first:
                raise RuntimeError("drop failed for first")
            original(name)

        monkeypatch.setattr(testsupport, "drop_database", fail_first)
        errors = await _cleanup_run_databases([first, second])
        assert len(errors) == 1
        assert "drop failed for first" in str(errors[0])
        assert testsupport.is_run_database(second) is False
        assert testsupport.is_run_database(first) is True
        primary_with_cleanup = RuntimeError("primary cleanup failure")
        _finish_cleanup(errors, primary_with_cleanup)
        notes = getattr(primary_with_cleanup, "__notes__", [])
        assert any("cleanup failed" in note and "drop failed for first" in note for note in notes)
    finally:
        monkeypatch.setattr(testsupport, "drop_database", original)
        for name in (first, second):
            if testsupport.is_run_database(name):
                await asyncio.to_thread(testsupport.drop_database, name)


async def _prove_upgrade_dump_restore(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
    *,
    config: Config | None,
    target: str,
    label: str,
    snapshot_file: bool = False,
    snapshot_stdin: bool = False,
) -> None:
    """Seed at the pre-upgrade revision, migrate with a dump, restore it.

    The source starts at the merge of both parents (ff57b3d53f67), is seeded
    with prose on scenes and a synthetically encrypted provider value, then
    reaches the configured target through prepare_database including its
    pre-migration dump. The real verification helper restores the dump into a
    fresh isolated target which, before any app start there, must still be at
    the pre-upgrade revision with the prepared novel, chapter, prose and
    decryptable value. The migrated source stays at the target revision and is
    untouched by the restore. Missing, corrupted, wrong-key and source-mutation
    probes run against the real PostgreSQL and the real dump archive.
    """

    async def run_verify(arguments: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if snapshot_stdin and "--snapshot" in arguments:
            arguments = list(arguments)
            snapshot_index = arguments.index("--snapshot") + 1
            snapshot_source = Path(arguments[snapshot_index])
            arguments[snapshot_index] = "-"
            kwargs["stdin"] = await asyncio.to_thread(snapshot_source.read_text, encoding="utf-8")
        return await asyncio.to_thread(_run_verify_restore, arguments, **kwargs)

    target_name = await asyncio.to_thread(
        testsupport.test_database, f"narrare_v2_migrations_restore_{label}"
    )
    corrupt_name = await asyncio.to_thread(
        testsupport.test_database, f"narrare_v2_migrations_corrupt_{label}"
    )
    _require_separate_run_databases(url, target_name, corrupt_name)

    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", synthetic_secret_key)

    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), REFERENCE_PREVIOUS)
    assert await _version_row(url) == REFERENCE_PREVIOUS

    novel_id, chapter_id, title, body = await _seed_prose_on_scenes(url)
    provider_id = uuid4()
    synthetic_plaintext = "sk-a5-synthetic-test-key"
    encrypted = save_key(provider_id, synthetic_plaintext)
    assert encrypted and encrypted != synthetic_plaintext
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO llm_providers (id, user_id, name, kind, base_url, "
                    "models_url, vendor, api_key, api_key_hint, created_at, updated_at) "
                    "VALUES (:id, :user_id, 'Synthetic', 'openai-chat', "
                    "'https://example.test/v1', NULL, NULL, :api_key, :hint, now(), now())"
                ),
                {
                    "id": provider_id,
                    "user_id": LOCAL_USER_ID,
                    "api_key": encrypted,
                    "hint": synthetic_plaintext[-4:],
                },
            )
    finally:
        await engine.dispose()
    assert load_key(provider_id, encrypted) == synthetic_plaintext

    source_database = make_url(url).database
    assert source_database is not None
    snapshot_path = tmp_path / f"snapshot-{label}.json"
    snapshot = await asyncio.to_thread(
        _run_verify_restore,
        [
            "snapshot",
            "--database",
            source_database,
            "--provider",
            str(provider_id),
            "--out",
            str(snapshot_path) if snapshot_file else "-",
        ],
        database_url=url,
        secret_key=synthetic_secret_key,
    )
    assert snapshot.returncode == 0, snapshot.stderr
    if snapshot_file:
        # The file branch: the helper wrote the snapshot itself; the stdout
        # carries the revision only.
        assert snapshot.stdout.strip() == REFERENCE_PREVIOUS
        snapshot_payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    else:
        snapshot_payload = json.loads(snapshot.stdout)
        snapshot_path.write_text(snapshot.stdout, encoding="utf-8")
        snapshot_path.chmod(0o600)
    assert snapshot_payload == {
        "revision": REFERENCE_PREVIOUS,
        "api_key": encrypted,
    }

    backup_dir = tmp_path / f"dumps-{label}"
    outcome = await prepare_database(url, backup=True, backup_dir=backup_dir, config=config)
    assert outcome.from_revision == REFERENCE_PREVIOUS
    assert outcome.to_revision == target
    assert outcome.bootstrapped is False
    dump = outcome.backup
    assert dump is not None and dump.is_file() and dump.parent == backup_dir
    assert dump.read_bytes()[:5] == b"PGDMP"
    assert await _version_row(url) == target

    source_before = await _restore_proof(url, novel_id, chapter_id, provider_id)
    assert source_before["revision"] == target
    assert source_before["novel_title"] == title
    assert source_before["chapter_title"] == title
    assert source_before["scene_bodies"] == [body]
    assert source_before["api_key"] == encrypted

    server = url.rsplit("/", 1)[0]
    await asyncio.to_thread(testsupport.ensure_database, target_name)
    primary_error: BaseException | None = None
    try:
        await asyncio.to_thread(testsupport.ensure_database, corrupt_name)
        target_url = f"{server}/{target_name}"
        synthetic_key_file = tmp_path / f"synthetic-key-{label}.txt"
        synthetic_key_file.write_text(synthetic_plaintext, encoding="utf-8")

        key_args = [
            "verify-key",
            "--database",
            source_database,
            "--provider",
            str(provider_id),
            "--snapshot",
            str(snapshot_path),
            "--synthetic-key-file",
            str(synthetic_key_file),
        ]
        key_check = await run_verify(
            key_args,
            database_url=url,
            secret_key=synthetic_secret_key,
        )
        assert key_check.returncode == 0, key_check.stderr
        assert "provider key decrypted" in key_check.stdout
        assert "provider key verified against pre-upgrade snapshot" in key_check.stdout

        changed_snapshot = tmp_path / f"changed-snapshot-{label}.json"
        changed_snapshot.write_text(
            json.dumps({"revision": REFERENCE_PREVIOUS, "api_key": "tampered-ciphertext"}),
            encoding="utf-8",
        )
        changed_snapshot.chmod(0o600)
        changed_key_args = list(key_args)
        changed_key_args[changed_key_args.index("--snapshot") + 1] = str(changed_snapshot)
        changed_key = await run_verify(
            changed_key_args,
            database_url=url,
            secret_key=synthetic_secret_key,
        )
        assert changed_key.returncode != 0
        assert "differs from the pre-upgrade snapshot" in changed_key.stderr

        wrong_secret_key = await run_verify(
            key_args,
            database_url=url,
            secret_key=Fernet.generate_key().decode(),
        )
        assert wrong_secret_key.returncode != 0
        assert "did not decrypt with the test key" in wrong_secret_key.stderr

        def verify_args(target_database: str, dump_path: Path) -> list[str]:
            return [
                "verify-restore",
                "--source-db",
                source_database,
                "--target-db",
                target_database,
                "--expected-target-revision",
                target,
                "--snapshot",
                str(snapshot_path),
                "--dump",
                str(dump_path),
                "--novel-id",
                str(novel_id),
                "--novel-title",
                title,
                "--chapter-id",
                str(chapter_id),
                "--chapter-title",
                title,
                "--prose",
                body,
                "--provider-id",
                str(provider_id),
                "--synthetic-key-file",
                str(synthetic_key_file),
            ]

        missing = tmp_path / f"expected-missing-{label}.dump"
        missing_result = await run_verify(
            verify_args(target_name, missing),
            database_url=url,
            secret_key=synthetic_secret_key,
        )
        assert missing_result.returncode != 0
        assert "expected dump is missing" in missing_result.stderr, missing_result.stderr

        positive = await run_verify(
            verify_args(target_name, dump),
            database_url=url,
            secret_key=synthetic_secret_key,
        )
        assert positive.returncode == 0, positive.stderr
        assert "provider key decrypted" in positive.stdout
        assert (
            f"restore verified: {dump.name} restored into {target_name} at "
            f"{REFERENCE_PREVIOUS} with book, chapter, prose and synthetic provider key"
            in positive.stdout
        )
        assert f"source database unchanged at {target}" in positive.stdout

        revision_result = await asyncio.to_thread(
            _run_verify_restore,
            ["revision", "--database", source_database],
            database_url=url,
            secret_key=synthetic_secret_key,
        )
        assert revision_result.returncode == 0, revision_result.stderr
        assert revision_result.stdout.strip() == target

        restored = await _restore_proof(target_url, novel_id, chapter_id, provider_id)
        assert restored["revision"] == REFERENCE_PREVIOUS
        assert restored["novel_title"] == title
        assert restored["chapter_title"] == title
        assert restored["scene_bodies"] == [body]
        assert restored["api_key"] == encrypted
        assert restored["api_key"] is not None
        assert load_key(provider_id, restored["api_key"]) == synthetic_plaintext

        source_after = await _restore_proof(url, novel_id, chapter_id, provider_id)
        assert source_after == source_before
        assert await _version_row(url) == target

        corrupt = tmp_path / f"corrupt-{label}.dump"
        corrupt.write_bytes(dump.read_bytes()[: int(dump.stat().st_size * 0.6)])
        corrupt_result = await run_verify(
            verify_args(corrupt_name, corrupt),
            database_url=url,
            secret_key=synthetic_secret_key,
        )
        assert corrupt_result.returncode != 0
        assert "pg_restore failed" in corrupt_result.stderr, corrupt_result.stderr

        await _fresh_database(corrupt_name)
        wrong_key = Fernet.generate_key().decode()
        wrong_key_result = await run_verify(
            verify_args(corrupt_name, dump),
            database_url=url,
            secret_key=wrong_key,
        )
        assert wrong_key_result.returncode != 0
        assert "did not decrypt with the test key" in wrong_key_result.stderr, (
            wrong_key_result.stderr
        )

        await _fresh_database(corrupt_name)
        wrapper_dir = tmp_path / f"pg-wrapper-{label}"
        wrapper_dir.mkdir()
        real_pg_restore = shutil.which("pg_restore")
        assert real_pg_restore is not None
        mutator = tmp_path / f"mutate-source-{label}.py"
        mutator.write_text(
            "import asyncio\n"
            "import os\n"
            "import asyncpg\n"
            "async def main():\n"
            "    connection = await asyncpg.connect(\n"
            "        host=os.environ['PGHOST'],\n"
            "        port=int(os.environ['PGPORT']),\n"
            "        user=os.environ['PGUSER'],\n"
            "        password=os.environ['PGPASSWORD'],\n"
            "        database=os.environ['MUTATE_SOURCE_DB'],\n"
            "    )\n"
            "    await connection.execute(\n"
            "        'UPDATE llm_providers SET api_key = $1',\n"
            "        'tampered-source-ciphertext',\n"
            "    )\n"
            "    await connection.close()\n"
            "asyncio.run(main())\n",
            encoding="utf-8",
        )
        wrapper = wrapper_dir / "pg_restore"
        wrapper.write_text(
            "#!/bin/sh\n"
            f"{shlex.quote(sys.executable)} {shlex.quote(str(mutator))} || exit $?\n"
            f'exec {shlex.quote(real_pg_restore)} "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(0o755)
        mutation_result = await run_verify(
            verify_args(corrupt_name, dump),
            database_url=url,
            secret_key=synthetic_secret_key,
            extra_env={
                "PATH": f"{wrapper_dir}{pathsep}{environ.get('PATH', '')}",
                "MUTATE_SOURCE_DB": source_database,
            },
        )
        assert mutation_result.returncode != 0
        assert "source database changed during restore verification" in mutation_result.stderr, (
            mutation_result.stderr
        )

        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("UPDATE llm_providers SET api_key = :api_key WHERE id = :id"),
                    {"api_key": encrypted, "id": provider_id},
                )
        finally:
            await engine.dispose()

        monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
        with pytest.raises(KeyUnavailableError):
            load_key(provider_id, restored["api_key"])
    except BaseException as error:
        primary_error = error
        raise
    finally:
        _finish_cleanup(
            await _cleanup_run_databases([target_name, corrupt_name]),
            primary_error,
        )


async def _create_guard_sentinel(url: str) -> None:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("CREATE TABLE IF NOT EXISTS a5_guard_sentinel (id integer)")
            )
    finally:
        await engine.dispose()


async def _guard_sentinel_exists(url: str) -> bool:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            exists = await connection.scalar(
                text("SELECT to_regclass('public.a5_guard_sentinel') IS NOT NULL")
            )
            return bool(exists)
    finally:
        await engine.dispose()


async def _drop_guard_sentinel(url: str) -> None:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS a5_guard_sentinel"))
    finally:
        await engine.dispose()


SYNTHETIC_PROVIDER_PLAINTEXT = "sk-a5-synthetic-test-key"
"""One synthetic provider value for the snapshot contract tests; never a real secret."""


async def _snapshot_source(
    url: str,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
    *,
    with_provider: bool = True,
) -> tuple[str, str, UUID, str]:
    """Bring the gate's database to the real head with one synthetic provider.

    Returns (source database name, revision, provider id, encrypted value) —
    the facts a snapshot of this database must carry. The revision and the
    provider key come from real migrations and a real row: a snapshot test
    never fakes the database read. With ``with_provider=False`` the row is
    left out, so the provider id names a provider the database does not know.
    """
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", synthetic_secret_key)
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), head_revision())
    revision_value = await _version_row(url)
    assert revision_value is not None  # the replay stamps exactly one head row
    provider_id = uuid4()
    encrypted = save_key(provider_id, SYNTHETIC_PROVIDER_PLAINTEXT)
    assert encrypted and encrypted != SYNTHETIC_PROVIDER_PLAINTEXT
    if with_provider:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                # The provider row's owner: the replay seeds no users, the
                # prose seed does (the precedent this follows).
                await connection.execute(
                    text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                    {"id": LOCAL_USER_ID},
                )
                await connection.execute(
                    text(
                        "INSERT INTO llm_providers (id, user_id, name, kind, base_url, "
                        "models_url, vendor, api_key, api_key_hint, created_at, updated_at) "
                        "VALUES (:id, :user_id, 'Synthetic', 'openai-chat', "
                        "'https://example.test/v1', NULL, NULL, :api_key, :hint, now(), now())"
                    ),
                    {
                        "id": provider_id,
                        "user_id": LOCAL_USER_ID,
                        "api_key": encrypted,
                        "hint": SYNTHETIC_PROVIDER_PLAINTEXT[-4:],
                    },
                )
        finally:
            await engine.dispose()
    source_database = make_url(url).database
    assert source_database is not None
    return source_database, revision_value, provider_id, encrypted


def _snapshot_arguments(source_database: str, provider_id: UUID, out: str) -> list[str]:
    return ["snapshot", "--database", source_database, "--provider", str(provider_id), "--out", out]


async def _run_snapshot(
    url: str,
    source_database: str,
    provider_id: UUID,
    out: str,
    synthetic_secret_key: str,
    *,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return await asyncio.to_thread(
        _run_verify_restore,
        _snapshot_arguments(source_database, provider_id, out),
        database_url=url,
        secret_key=synthetic_secret_key,
        cwd=cwd,
    )


async def test_capture_snapshot_creates_parent_and_mode_0600(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """`--out <file>` creates a missing parent and the file at mode 0600 (P4)."""
    source_database, revision_value, provider_id, encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    target = tmp_path / "missing" / "before.json"
    result = await _run_snapshot(
        url, source_database, provider_id, str(target), synthetic_secret_key
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload == {"revision": revision_value, "api_key": encrypted}
    assert target.parent.is_dir()
    assert (target.stat().st_mode & 0o777) == 0o600
    assert result.stdout.strip() == revision_value  # stdout carries the revision only
    assert result.stderr == ""


async def test_capture_snapshot_stdout_dash_writes_only_json_and_no_file(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """`--out -` writes one JSON document to stdout and touches no file (P4)."""
    source_database, revision_value, provider_id, encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    result = await _run_snapshot(
        url, source_database, provider_id, "-", synthetic_secret_key, cwd=tmp_path
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout.count("\n") == 1  # one document, one line
    assert json.loads(result.stdout) == {"revision": revision_value, "api_key": encrypted}
    # No file anywhere in the process's working directory.
    assert await _listed(tmp_path) == []


async def test_capture_snapshot_replaces_an_existing_file_atomically_with_mode_0600(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """An existing file is replaced atomically: new inode, mode 0600, no tail bytes (P4)."""
    source_database, revision_value, provider_id, encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    target = tmp_path / "existing.json"
    target.write_text("S" * 512, encoding="utf-8")  # longer than any snapshot JSON
    target.chmod(0o644)
    inode_before = target.stat().st_ino
    result = await _run_snapshot(
        url, source_database, provider_id, str(target), synthetic_secret_key
    )
    assert result.returncode == 0, result.stderr
    expected = json.dumps({"revision": revision_value, "api_key": encrypted})
    assert target.read_text(encoding="utf-8") == expected  # replaced, no tail bytes
    assert target.stat().st_ino != inode_before  # replaced atomically, not truncated
    # The new file is private regardless of the mode the old file carried.
    assert (target.stat().st_mode & 0o777) == 0o600
    assert await _listed(tmp_path, ".existing.json.*.tmp") == []
    assert result.stdout.strip() == revision_value


async def test_capture_snapshot_unknown_provider_is_an_error_line_and_creates_nothing(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """A failed database read is `error: ...` with exit 1; no folder, no file (P4)."""
    source_database, _revision_value, provider_id, _encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key, with_provider=False
    )
    target = tmp_path / "missing" / "never.json"
    result = await _run_snapshot(
        url, source_database, provider_id, str(target), synthetic_secret_key
    )
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert "no encrypted provider key" in result.stderr
    assert not target.parent.exists()  # the failure came before any folder
    assert not target.exists()


async def test_capture_snapshot_path_errors_are_error_lines_and_create_nothing(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """A path error at the file becomes one `error: ...` line; nothing is created (P4)."""
    source_database, _revision_value, provider_id, _encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    blocked = blocker / "before.json"
    result = await _run_snapshot(
        url, source_database, provider_id, str(blocked), synthetic_secret_key
    )
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.stderr
    assert "could not write snapshot" in result.stderr
    assert result.stderr.count("\n") == 1
    assert not blocked.is_file()  # a parent component is a file, nothing created
    assert await _listed(tmp_path, ".*.tmp") == []

    as_directory = tmp_path / "folder.json"
    as_directory.mkdir()
    result = await _run_snapshot(
        url, source_database, provider_id, str(as_directory), synthetic_secret_key
    )
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.stderr
    assert "could not write snapshot" in result.stderr
    assert result.stderr.count("\n") == 1
    assert not as_directory.is_file()  # the target is a directory, still no file
    assert await _listed(tmp_path, ".*.tmp") == []


async def test_capture_snapshot_failed_write_keeps_the_previous_content(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """A write that fails on the temp file leaves the target untouched (P4).

    The fault injection wraps the snapshot's temporary handle and raises
    ``OSError(28, "No space left on device")`` on write — the handle only, no
    sleep, no marker. The permanent target was never opened, so its previous
    content and mode survive, the temporary file is removed, and the failure
    becomes the script's single ``error: ...`` line.
    """
    source_database, _revision_value, provider_id, _encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    parsed = make_url(url)
    monkeypatch.setenv("PGHOST", parsed.host or "")
    monkeypatch.setenv("PGPORT", str(parsed.port or 5432))
    monkeypatch.setenv("PGUSER", parsed.username or "")
    monkeypatch.setenv("PGPASSWORD", parsed.password or "")
    target = tmp_path / "before.json"
    target.write_text("previous content", encoding="utf-8")
    target.chmod(0o644)
    spec = importlib.util.spec_from_file_location("verify_restore", VERIFY_RESTORE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    capture_snapshot = cast("Any", module).capture_snapshot

    real_fdopen = os.fdopen

    class _WriteFails:
        """Delegates everything to the real handle; write() fails, as a full disk would."""

        def __init__(self, handle: IO[str]) -> None:
            self._handle = handle

        def __getattr__(self, name: str) -> Any:
            return getattr(self._handle, name)

        def write(self, _data: str) -> int:
            raise OSError(28, "No space left on device")

        def __enter__(self) -> _WriteFails:
            return self

        def __exit__(self, *_args: object) -> None:
            self._handle.close()

    def broken_fdopen(descriptor: int, *args: Any, **kwargs: Any) -> Any:
        # Only the snapshot's own temporary file fails; every other descriptor
        # passes through untouched.
        opened = os.fstat(descriptor)
        handle = cast("IO[str]", real_fdopen(descriptor, *args, **kwargs))
        for candidate in target.parent.glob(f".{target.name}.*.tmp"):
            if os.path.samestat(opened, candidate.stat()):
                return _WriteFails(handle)
        return handle

    monkeypatch.setattr(os, "fdopen", broken_fdopen)
    arguments = SimpleNamespace(
        database=source_database, provider=str(provider_id), out=str(target)
    )
    with pytest.raises(module.VerificationFailedError) as failed:
        await capture_snapshot(arguments)
    assert "could not write snapshot" in str(failed.value)
    assert "No space left on device" in str(failed.value)
    # Neither content nor mode changed: the target was never opened for writing.
    assert target.read_text(encoding="utf-8") == "previous content"
    assert (target.stat().st_mode & 0o777) == 0o644
    assert await _listed(tmp_path, ".before.json.*.tmp") == []


async def test_verify_key_verifies_the_file_capture_snapshot_wrote(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """The snapshot file feeds verify-key: same stored key, decryptable value (P5)."""
    source_database, _revision_value, provider_id, _encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    target = tmp_path / "snapshot.json"
    result = await _run_snapshot(
        url, source_database, provider_id, str(target), synthetic_secret_key
    )
    assert result.returncode == 0, result.stderr
    key_file = tmp_path / "synthetic-key.txt"
    key_file.write_text(SYNTHETIC_PROVIDER_PLAINTEXT, encoding="utf-8")
    verified = await asyncio.to_thread(
        _run_verify_restore,
        [
            "verify-key",
            "--database",
            source_database,
            "--provider",
            str(provider_id),
            "--snapshot",
            str(target),
            "--synthetic-key-file",
            str(key_file),
        ],
        database_url=url,
        secret_key=synthetic_secret_key,
    )
    assert verified.returncode == 0, verified.stderr
    assert "provider key decrypted" in verified.stdout
    assert "provider key verified against pre-upgrade snapshot" in verified.stdout


async def test_verify_key_reads_snapshot_from_stdin(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """`verify-key --snapshot -` reads the same JSON from stdin (P5)."""
    source_database, _revision_value, provider_id, _encrypted = await _snapshot_source(
        url, monkeypatch, synthetic_secret_key
    )
    target = tmp_path / "snapshot.json"
    result = await _run_snapshot(
        url, source_database, provider_id, str(target), synthetic_secret_key
    )
    assert result.returncode == 0, result.stderr
    key_file = tmp_path / "synthetic-key.txt"
    key_file.write_text(SYNTHETIC_PROVIDER_PLAINTEXT, encoding="utf-8")
    verified = await asyncio.to_thread(
        _run_verify_restore,
        [
            "verify-key",
            "--database",
            source_database,
            "--provider",
            str(provider_id),
            "--snapshot",
            "-",
            "--synthetic-key-file",
            str(key_file),
        ],
        database_url=url,
        secret_key=synthetic_secret_key,
        stdin=target.read_text(encoding="utf-8"),
    )
    assert verified.returncode == 0, verified.stderr
    assert "provider key decrypted" in verified.stdout
    assert "provider key verified against pre-upgrade snapshot" in verified.stdout


async def test_upgrade_dump_restores_the_snapshot_file_capture_snapshot_wrote(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """verify-restore consumes the file the helper wrote itself (P5, file branch)."""
    snapshot_file = tmp_path / "snapshot-file.json"
    await _prove_upgrade_dump_restore(
        url,
        tmp_path,
        monkeypatch,
        synthetic_secret_key,
        config=None,
        target=head_revision(),
        label="file",
        snapshot_file=True,
    )
    payload = json.loads(snapshot_file.read_text(encoding="utf-8"))
    assert payload["revision"] == REFERENCE_PREVIOUS
    assert (snapshot_file.stat().st_mode & 0o777) == 0o600  # the helper's own creation mode


async def test_restore_proof_refuses_attached_mode_before_dropping_anything(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Attached E2E databases are refused before any destructive setup."""
    await _create_guard_sentinel(url)
    try:
        monkeypatch.setattr(
            testsupport,
            "_ATTACH",
            make_url(url).set(database="attached_live_instance"),
        )
        with pytest.raises(RuntimeError, match="NARRE_E2E_ATTACH"):
            await _prove_upgrade_dump_restore(
                url,
                tmp_path,
                monkeypatch,
                "unused-secret-key",
                config=None,
                target=REFERENCE_TARGET,
                label="attached",
            )
        assert await _guard_sentinel_exists(url)
    finally:
        await _drop_guard_sentinel(url)


async def test_restore_proof_refuses_aliased_targets_before_migrating(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A target alias to the source database is refused before any write."""
    await _create_guard_sentinel(url)
    try:
        source_name = make_url(url).database
        assert source_name is not None

        def alias_database(_prefix: str) -> str:
            return source_name

        monkeypatch.setattr(testsupport, "test_database", alias_database)
        with pytest.raises(RuntimeError, match="distinct run-owned scratch databases"):
            await _prove_upgrade_dump_restore(
                url,
                tmp_path,
                monkeypatch,
                "unused-secret-key",
                config=None,
                target=REFERENCE_TARGET,
                label="aliased",
            )
        assert await _guard_sentinel_exists(url)
    finally:
        await _drop_guard_sentinel(url)


async def test_upgrade_dump_restores_reference_pair_into_fresh_target(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """The fixed reference pair stays proven even when main gains migrations."""
    fixed_config = _history_config_through(tmp_path, REFERENCE_TARGET)
    await _prove_upgrade_dump_restore(
        url,
        tmp_path,
        monkeypatch,
        synthetic_secret_key,
        config=fixed_config,
        target=REFERENCE_TARGET,
        label="ref",
    )


async def test_upgrade_dump_restores_with_snapshot_on_stdin(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """The reference pair proves verify-key and verify-restore with `--snapshot -`."""
    fixed_config = _history_config_through(tmp_path, REFERENCE_TARGET)
    await _prove_upgrade_dump_restore(
        url,
        tmp_path,
        monkeypatch,
        synthetic_secret_key,
        config=fixed_config,
        target=REFERENCE_TARGET,
        label="stdin",
        snapshot_stdin=True,
    )


async def test_upgrade_dump_restores_actual_current_head_into_fresh_target(
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_secret_key: str,
) -> None:
    """The actual current head stays proven after the reference target."""
    actual_head = head_revision()
    ancestors = {
        revision.revision
        for revision in ScriptDirectory.from_config(default_config()).walk_revisions(
            "base", actual_head
        )
    }
    assert REFERENCE_TARGET in ancestors
    await _prove_upgrade_dump_restore(
        url,
        tmp_path,
        monkeypatch,
        synthetic_secret_key,
        config=None,
        target=actual_head,
        label="head",
    )


async def test_verify_restore_owner_check_refuses_a_table_owned_by_another_role(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner check is a real refusal, not a branch that cannot fail."""
    server = url.rsplit("/", 1)[0]
    parsed = make_url(url)
    target_name = await asyncio.to_thread(testsupport.test_database, "narrare_v2_migrations_owner")
    role = f"nr_restore_owner_{uuid4().hex[:8]}"
    await _fresh_database(target_name)
    admin: AsyncEngine | None = None
    primary_error: BaseException | None = None
    try:
        admin = create_async_engine(f"{server}/postgres", isolation_level="AUTOCOMMIT")
        async with admin.connect() as connection:
            await connection.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
        engine = create_async_engine(f"{server}/{target_name}")
        try:
            async with engine.begin() as connection:
                await connection.execute(text("CREATE TABLE foreign_table (id integer)"))
                await connection.execute(text(f'ALTER TABLE foreign_table OWNER TO "{role}"'))
        finally:
            await engine.dispose()
        spec = importlib.util.spec_from_file_location("verify_restore", VERIFY_RESTORE)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        verify_restore = cast("Any", module)
        monkeypatch.setenv("PGHOST", parsed.host or "")
        monkeypatch.setenv("PGPORT", str(parsed.port or 5432))
        monkeypatch.setenv("PGUSER", parsed.username or "")
        monkeypatch.setenv("PGPASSWORD", parsed.password or "")
        with pytest.raises(verify_restore.VerificationFailedError) as failed:
            await verify_restore.require_restored_owner(target_name)
        assert "owned by a role other than PGUSER" in str(failed.value)
    except BaseException as error:
        primary_error = error
        raise
    finally:
        cleanup_errors = await _cleanup_run_databases([target_name])
        if admin is not None:
            try:
                async with admin.connect() as connection:
                    await connection.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
            except Exception as error:
                cleanup_errors.append(error)
            finally:
                try:
                    await admin.dispose()
                except Exception as error:
                    cleanup_errors.append(error)
        _finish_cleanup(cleanup_errors, primary_error)


@pytest.fixture
def legacy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    volume = tmp_path / "legacy"
    volume.mkdir()
    monkeypatch.setenv("NARRE_LEGACY_PGDATA", str(volume))
    monkeypatch.delenv("NARRE_NEW_INSTALLATION", raising=False)
    return volume


async def _empty_start_refusal(url: str) -> str:
    await drop_every_table(url)
    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup=False)

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            assert not await connection.scalar(
                text("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
            )
    finally:
        await engine.dispose()
    message = str(refused.value)
    assert f"the database {make_url(url).database} is empty" in message
    assert "nothing was written" in message
    assert '"Moving an existing installation from PostgreSQL 17" in docs/user/install.md' in message
    return message


@pytest.mark.parametrize("declaration", [None, "false", "TRUE"])
async def test_empty_database_without_declaration_is_refused(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch, declaration: str | None
) -> None:
    if declaration is not None:
        monkeypatch.setenv("NARRE_NEW_INSTALLATION", declaration)
    message = await _empty_start_refusal(url)
    assert "nothing declares this as a new installation" in message
    assert "NARRE_NEW_INSTALLATION=true" in message


async def test_empty_database_beside_a_declared_new_installation_boots(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    await drop_every_table(url)
    await prepare_database(url, backup=False)
    assert await _version_row(url) == head_revision()


@pytest.mark.parametrize("major", ["17", "19"])
async def test_empty_database_beside_legacy_data_is_refused(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch, major: str
) -> None:
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    await asyncio.to_thread((legacy / "PG_VERSION").write_text, f"{major}\n")
    await drop_every_table(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP EXTENSION unaccent"))
        message = await _empty_start_refusal(url)
        assert f"{legacy} (NARRE_LEGACY_PGDATA) holds PostgreSQL {major}" in message
        async with engine.connect() as connection:
            assert not await connection.scalar(
                text("SELECT 1 FROM pg_extension WHERE extname = 'unaccent'")
            )
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent"))
        await engine.dispose()


@pytest.mark.parametrize("operation", ["read", "list"])
async def test_unreadable_legacy_volume_is_refused(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    import os

    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    version = legacy / "PG_VERSION"
    await asyncio.to_thread(version.write_text, "17\n")
    read_text = Path.read_text
    scandir = os.scandir

    def denied_read(path: Path, *args: Any, **kwargs: Any) -> str:
        if path == version:
            raise PermissionError
        return read_text(path, *args, **kwargs)

    def denied_list(path: Any = ".") -> Any:
        if path == legacy or path == str(legacy):
            raise PermissionError
        return scandir(path)

    if operation == "read":
        monkeypatch.setattr(Path, "read_text", denied_read)
    else:
        monkeypatch.setattr(os, "scandir", denied_list)
    assert "not readable" in await _empty_start_refusal(url)


@pytest.mark.parametrize("version", [None, b"1", b"170", b"1x", b" 17", b"17\n18", b"\xff"])
async def test_legacy_volume_with_an_invalid_version_is_refused(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch, version: bytes | None
) -> None:
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    await asyncio.to_thread((legacy / "base").mkdir)
    if version is not None:
        await asyncio.to_thread((legacy / "PG_VERSION").write_bytes, version)
    assert "not readable" in await _empty_start_refusal(url)


async def test_missing_legacy_path_is_refused(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await asyncio.to_thread(legacy.rmdir)
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    assert f"{legacy} (NARRE_LEGACY_PGDATA) is not mounted" in await _empty_start_refusal(url)


async def test_declared_new_installation_on_a_database_with_tables_is_refused(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await drop_every_table(url)
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    await prepare_database(url, backup=False)
    with pytest.raises(MigrationRefused, match="docker compose up -d again"):
        await prepare_database(url, backup=False)


async def test_database_with_tables_boots_with_the_legacy_volume_mounted(
    url: str, legacy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await drop_every_table(url)
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    await prepare_database(url, backup=False)
    monkeypatch.delenv("NARRE_NEW_INSTALLATION")
    await asyncio.to_thread((legacy / "PG_VERSION").write_text, "17\n")
    await prepare_database(url, backup=False)
    assert await _version_row(url) == head_revision()


async def test_without_the_legacy_variable_nothing_is_checked(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NARRE_LEGACY_PGDATA", raising=False)
    await drop_every_table(url)
    await prepare_database(url, backup=False)
    monkeypatch.setenv("NARRE_NEW_INSTALLATION", "true")
    await prepare_database(url, backup=False)
    assert await _version_row(url) == head_revision()


async def test_a_foreign_table_is_refused_by_the_bootstrap_check(url: str, legacy: Path) -> None:
    await drop_every_table(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE unrelated (id integer)"))
        with pytest.raises(MigrationRefused, match="schema matches neither"):
            await prepare_database(url, backup=False)
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# PostgreSQL 19 requirement
# ---------------------------------------------------------------------------


def test_server_major_is_exactly_19() -> None:
    assert (REQUIRED_SERVER_MAJOR, MAX_SERVER_MAJOR) == (19, 19)
    assert supports_server(190000)
    assert supports_server(190410)
    assert not supports_server(170006)
    assert not supports_server(180009)
    assert not supports_server(200000)
    older = server_refusal(170006)
    assert "PostgreSQL 19" in older
    assert "17" in older
    assert "Moving your own server to PostgreSQL 19" in older
    newer = server_refusal(200000)
    assert "190000" in newer and "200000" in newer
    assert "20" in newer


async def _listed(directory: Path, pattern: str | None = None) -> list[Path]:
    """The directory's entries by name, a ``Path.glob`` pattern optional, read off the loop.

    These tests are async and listing the dump directory blocks, so the listing runs in a
    worker thread (ASYNC240). Without a pattern every entry is listed, as ``iterdir`` does.
    """

    def entries() -> list[Path]:
        paths = directory.iterdir() if pattern is None else directory.glob(pattern)
        return sorted(paths, key=lambda path: path.name)

    return await asyncio.to_thread(entries)


async def test_first_boot_takes_no_dump_of_the_empty_schema(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh first boot — extensions, no tables — migrates with no dump.

    The dump protects prose (D5) and an empty schema has none: the product
    owner's 2026-10-31 decision takes no copy of nothing, which also keeps
    pg_dump out of the first boot's requirements.
    """
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_BACKUP_DIR", str(tmp_path))
    await drop_every_table(url)

    outcome = await prepare_database(url, backup=True)

    assert outcome.from_revision is None  # every revision was pending
    assert outcome.to_revision == head_revision()
    assert outcome.backup is None
    assert await _listed(tmp_path) == []
    assert await _version_row(url) == head_revision()  # the replay ran regardless


async def test_pending_revision_writes_a_dump(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run with pending revisions takes the restorable copy first (D5)."""
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    # Premise shift (product owner, 2026-10-31): a dump requires pending
    # revisions AND tables — a replay onto an empty database takes none
    # (the test below). The pending-with-tables shape is the first upgrade:
    # the 0.2.0 snapshot loaded onto an empty database, models-built and
    # unversioned.
    await drop_every_table(url)
    await _load_snapshot(url, SNAPSHOT)

    outcome = await prepare_database(url, backup_dir=tmp_path)

    assert outcome.from_revision is None  # no history yet: the stamp was pending
    assert outcome.backup is not None
    assert outcome.backup.parent == tmp_path
    assert outcome.backup.read_bytes()[:5] == b"PGDMP"


async def test_up_to_date_database_writes_no_dump(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second run has nothing pending: no dump, no DDL, head to head (D5)."""
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    # The first run needs a dump to have something to not repeat: a
    # table-bearing pending database (the first-upgrade shape) — an empty
    # one takes no dump at all since the 2026-10-31 first-boot skip.
    await drop_every_table(url)
    await _load_snapshot(url, SNAPSHOT)
    first = await prepare_database(url, backup_dir=tmp_path)
    assert first.backup is not None  # sanity: the pending run did take its dump
    files_before = [path.name for path in await _listed(tmp_path)]

    # The versioned-at-head path: two consecutive runs, the second does nothing.
    second = await prepare_database(url, backup_dir=tmp_path)

    assert (second.from_revision, second.to_revision) == (head_revision(), head_revision())
    assert second.bootstrapped is False
    assert second.backup is None
    assert [path.name for path in await _listed(tmp_path)] == files_before
    assert await _models_diff(url) == []  # and no DDL happened either


async def test_failing_backup_command_migrates_nothing(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No dump, no migration: the refusal names both ways out (review focus 5)."""
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "false {url} {file}")
    await reset_schema(url)  # tables: since 2026-10-31 an empty database attempts no dump

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)

    message = str(refused.value)
    assert isinstance(refused.value.__cause__, BackupFailed)
    assert "postgresql-client" in message  # way out one: install the client
    assert "NARRE_MIGRATION_BACKUP=skip" in message  # way out two: own copy taken
    # Nothing migrated: the version table never came into existence.
    with pytest.raises(ProgrammingError) as missing:
        await _version_row(url)
    assert getattr(missing.value.__cause__, "sqlstate", None) == UNDEFINED_TABLE
    # The failed run released the lock in its finally: the next start works.
    recovered = await prepare_database(url, backup=False)
    assert recovered.to_revision == head_revision()


async def test_empty_backup_command_is_a_named_refusal(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A NARRE_BACKUP_COMMAND that resolves to nothing is BackupFailed, not IndexError."""
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "   ")
    await reset_schema(url)  # tables: since 2026-10-31 an empty database attempts no dump

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)

    assert isinstance(refused.value.__cause__, BackupFailed)
    assert "empty command" in str(refused.value.__cause__)
    assert await _listed(tmp_path) == []  # nothing that looks like a dump was kept
    # Nothing migrated: the version table never came into existence.
    with pytest.raises(ProgrammingError) as missing:
        await _version_row(url)
    assert getattr(missing.value.__cause__, "sqlstate", None) == UNDEFINED_TABLE


async def test_failed_file_form_leaves_no_dump(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed pg_dump --file run leaves its zero-byte target behind — we do not.

    pg_dump opens the output file before it connects, so a failing run (here:
    an unresolvable host) exits leaving a zero-byte ``*.dump``. That file must
    not survive as a dump, and must not evict a restorable one from retention.
    """
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv(
        "NARRE_BACKUP_COMMAND",
        "pg_dump --format=custom --no-owner --file {file} "
        "--host nosuchhost.invalid --dbname narrare",
    )
    await reset_schema(url)  # tables: since 2026-10-31 an empty database attempts no dump

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)

    assert isinstance(refused.value.__cause__, BackupFailed)
    assert await _listed(tmp_path) == []


async def test_fake_dump_file_is_refused_and_removed(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command that exits 0 with an empty ``{file}`` is refused — and leaves nothing.

    ``touch {file}`` succeeds, creates a zero-byte dump, and writes nothing to
    stdout: the acceptance probe must refuse it, and the artifact must not
    survive as a dump (the same class of leftover a failed --file run leaves).
    """
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "touch {file}")
    await reset_schema(url)  # tables: since 2026-10-31 an empty database attempts no dump

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)

    assert isinstance(refused.value.__cause__, BackupFailed)
    assert await _listed(tmp_path) == []


async def test_garbage_dump_file_is_refused_and_removed(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command that exits 0 writing non-dump bytes into ``{file}`` is refused.

    ``pg_dump {url} --file {file}`` without ``--format=custom`` is the
    operator's plausible mistake: the run succeeds, the file is non-empty —
    and ``pg_restore`` cannot read a word of it. A non-empty ``{file}`` was
    the one artifact shape acceptance let through; the ``PGDMP`` magic is
    required on whichever file the run left, and nothing survives.
    """
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv(
        "NARRE_BACKUP_COMMAND",
        "sh -c 'printf not-a-dump > {file}; printf ran > {file}.ran'",
    )
    await reset_schema(url)  # tables: since 2026-10-31 an empty database attempts no dump

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)

    assert isinstance(refused.value.__cause__, BackupFailed)
    # The sentinel proves the {file} placeholder was really substituted and
    # the command ran (issue #496); only the sentinel survives, no dump.
    ran_files = await _listed(tmp_path, "*.ran")
    assert len(ran_files) == 1 and ran_files[0].read_text() == "ran"
    assert not any(p.suffix in {".dump", ".partial"} for p in await _listed(tmp_path))
    for path in ran_files:
        path.unlink()
    # Nothing migrated: the version table never came into existence.
    with pytest.raises(ProgrammingError) as missing:
        await _version_row(url)
    assert getattr(missing.value.__cause__, "sqlstate", None) == UNDEFINED_TABLE


async def test_truncated_dump_is_refused_and_removed(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dump cut mid-TOC carries the ``PGDMP`` magic and is no restore point.

    The magic probe alone accepted a truncated archive: a dump killed by a
    full disk — or cut by anything between pg_dump and the file — passed
    acceptance, and the upgrade proceeded without a usable copy. The
    toolchain the restore itself needs is the judge: ``pg_restore --list``
    reads the archive's table of contents, and only exit 0 accepts the dump
    (CodeRabbit round 3). The bytes are a real dump's, truncated to ~60 %
    with the header intact.
    """
    await _require_matching_pg_toolchain(url)
    kept = tmp_path / "kept"
    dumps = tmp_path / "dumps"
    real = await dump_database(url, kept)
    payload = tmp_path / "truncated.dump"
    payload.write_bytes(real.read_bytes()[: int(real.stat().st_size * 0.6)])
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", f"sh -c 'cat {payload} > {{file}}'")

    with pytest.raises(BackupFailed) as failed:
        await dump_database(url, dumps)

    assert "pg_restore" in str(failed.value)  # the judge, named
    assert list(dumps.iterdir()) == []  # the truncated artifact did not survive
    assert len(list(kept.iterdir())) == 1  # and the refusal evicted nothing


@pytest.mark.parametrize(
    ("failure", "named"),
    [
        pytest.param(
            OSError("pg_restore could not be started"),
            "could not be run",
            id="oserror",
        ),
        pytest.param(
            subprocess.TimeoutExpired(["pg_restore"], 5),
            "did not finish within",
            id="timeout",
        ),
    ],
)
async def test_failed_acceptance_probe_leaves_no_dump(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, named: str
) -> None:
    """A probe that cannot run or cannot finish cleans like one that refuses (round 3, fix 2).

    pg_dump succeeding is not the dump counting: the acceptance probes are
    part of the run, and a probe whose subprocess cannot start (OSError) or
    dies on the timeout must leave as little behind as a non-zero exit —
    no ``*.dump`` that was never proven restorable.
    """
    await _require_matching_pg_toolchain(url)
    real_run = cast("Any", subprocess.run)

    def _probe_never_runs(command: list[str], *args: Any, **kwargs: Any) -> Any:
        if command[:2] == ["pg_restore", "--list"]:
            raise failure
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _probe_never_runs)

    with pytest.raises(BackupFailed) as failed:
        await dump_database(url, tmp_path)

    assert named in str(failed.value)  # the refusal names its branch
    assert await _listed(tmp_path) == []  # the unproven dump did not survive


async def test_stalled_dump_command_times_out(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dump that never finishes cannot block a migration forever (NARRE_BACKUP_TIMEOUT).

    A pg_dump that stalls — or sits at a password prompt — must not hold the
    migration hostage: the subprocess is bounded by ``NARRE_BACKUP_TIMEOUT``
    (seconds, default 300), the expired run is ``BackupFailed``, and the
    refusal migrates nothing and leaves no artifact behind.
    """
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "sh -c 'sleep 30; exit 0'")
    monkeypatch.setenv("NARRE_BACKUP_TIMEOUT", "1")
    await reset_schema(url)  # tables: an empty database attempts no dump

    started = monotonic()
    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)
    elapsed = monotonic() - started

    assert elapsed < 15  # the timeout, ~1s — not the command's 30
    assert isinstance(refused.value.__cause__, BackupFailed)
    assert "NARRE_BACKUP_TIMEOUT" in str(refused.value.__cause__)
    assert await _listed(tmp_path) == []  # nothing that looks like a dump was kept
    # Nothing migrated: the version table never came into existence.
    with pytest.raises(ProgrammingError) as missing:
        await _version_row(url)
    assert getattr(missing.value.__cause__, "sqlstate", None) == UNDEFINED_TABLE


async def test_bad_backup_timeout_is_a_named_refusal(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A NARRE_BACKUP_TIMEOUT that is not a positive number is BackupFailed.

    The value is resolved before any work starts — no sink is opened, no
    artifact survives, nothing is migrated. The no-open pin is what bites
    on the order: with the timeout resolved after ``partial.open``, the
    sink descriptor leaked until garbage collection surfaced it as an
    unraisable warning — timing-dependent. Here it is an assertion.
    """
    opened: list[str] = []
    real_open = Path.open

    def _recording_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        # Scoped to tmp_path: Path.open is process-global, so unrelated
        # pytest/importlib reads make an unscoped recorder seed-dependent (#1193).
        if self.is_relative_to(tmp_path):
            opened.append(self.name)
        return cast("IO[bytes]", real_open(self, *args, **kwargs))

    monkeypatch.setattr(Path, "open", _recording_open)
    for value in ("not-a-number", "0", "-5"):
        monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
        monkeypatch.setenv("NARRE_BACKUP_TIMEOUT", value)
        await reset_schema(url)  # tables: an empty database attempts no dump

        with pytest.raises(MigrationRefused) as refused:
            await prepare_database(url, backup_dir=tmp_path)

        assert isinstance(refused.value.__cause__, BackupFailed)
        assert "NARRE_BACKUP_TIMEOUT" in str(refused.value.__cause__)
        assert opened == []  # the refusal happened before any sink was opened
        assert await _listed(tmp_path) == []
        # Nothing migrated: the version table never came into existence.
        with pytest.raises(ProgrammingError) as missing:
            await _version_row(url)
        assert getattr(missing.value.__cause__, "sqlstate", None) == UNDEFINED_TABLE


async def test_sink_close_failure_is_a_named_refusal(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sink that fails at close time (ENOSPC, EIO) is BackupFailed, not raw OSError.

    The close flushes what ``subprocess.run`` streamed; a failure there has
    nothing to do with running the command, and must be named as the write
    that did not land.
    """
    await _require_matching_pg_toolchain(url)
    real_open = Path.open

    class _CloseFails:
        """Delegates everything to the real handle; close() fails, as a full disk would."""

        def __init__(self, handle: IO[bytes]) -> None:
            self._handle = handle

        def __getattr__(self, name: str) -> Any:
            return getattr(self._handle, name)

        def close(self) -> None:
            self._handle.close()
            raise OSError(28, "No space left on device")

        def __enter__(self) -> _CloseFails:
            return self

        def __exit__(self, *_args: object) -> None:
            self.close()

    def _open_with_broken_close(self: Path, *args: Any, **kwargs: Any) -> Any:
        handle = cast("IO[bytes]", real_open(self, *args, **kwargs))
        if self.name.endswith(".dump.partial"):
            return _CloseFails(handle)
        return handle

    monkeypatch.setattr(Path, "open", _open_with_broken_close)

    with pytest.raises(BackupFailed) as failed:
        await dump_database(url, tmp_path)

    assert "could not write" in str(failed.value)  # the write, not the command, is named
    assert await _listed(tmp_path) == []  # the half-written sink did not survive


async def test_unwritable_backup_directory_is_a_named_refusal(url: str, tmp_path: Path) -> None:
    """A dump directory that cannot be created or written is BackupFailed, not a crash."""
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)  # read and enter, no write — enough to fail both ways

    try:
        # The directory cannot be created under the locked parent.
        with pytest.raises(BackupFailed):
            await dump_database(url, locked / "backups")
        # The stdout sink cannot be opened inside the locked directory.
        with pytest.raises(BackupFailed):
            await dump_database(url, locked)
    finally:
        locked.chmod(0o700)  # let tmp_path's own cleanup remove it


async def test_malformed_backup_command_template_is_a_named_refusal(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A template that cannot be resolved is BackupFailed, not KeyError/ValueError."""
    for template in (
        "pg_dump {url",  # ValueError: single '{' in the format string
        "pg_dump {oops} {file}",  # KeyError: a placeholder the template does not get
        'pg_dump "{url} {file}',  # ValueError: shlex finds no closing quotation
    ):
        monkeypatch.setenv("NARRE_BACKUP_COMMAND", template)
        with pytest.raises(BackupFailed):
            await dump_database(url, tmp_path)


async def test_unparseable_or_databaseless_url_is_a_named_refusal(tmp_path: Path) -> None:
    """A URL that cannot parse or names no database is BackupFailed, not a raw error."""
    for malformed, reason in (
        ("not a url", "does not parse"),  # ArgumentError from SQLAlchemy's parser
        ("postgresql+asyncpg://host:5432", "names no database"),  # database is None
        ("postgresql+asyncpg://host/", "names no database"),  # database is ""
    ):
        with pytest.raises(BackupFailed) as failed:
            await dump_database(malformed, tmp_path)
        assert reason in str(failed.value)
        assert await _listed(tmp_path) == []  # nothing that looks like a dump was kept


async def test_stdout_that_is_not_a_dump_is_refused(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Output that no pg_restore could read is refused — no valid-looking dump left."""
    await _require_matching_pg_toolchain(url)
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "pg_dump")
    monkeypatch.setenv("NARRE_BACKUP_COMMAND", "printf 'not a dump'")
    await reset_schema(url)  # tables: since 2026-10-31 an empty database attempts no dump

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url, backup_dir=tmp_path)

    assert isinstance(refused.value.__cause__, BackupFailed)
    assert await _listed(tmp_path) == []  # nothing that looks like a dump was kept
    # Nothing migrated: the version table never came into existence.
    with pytest.raises(ProgrammingError) as missing:
        await _version_row(url)
    assert getattr(missing.value.__cause__, "sqlstate", None) == UNDEFINED_TABLE


async def test_dump_retention_keeps_the_newest(url: str, tmp_path: Path) -> None:
    """The newest ``keep`` dumps remain; the dump just written is never its own victim."""
    await _require_matching_pg_toolchain(url)
    dumps = [await dump_database(url, tmp_path) for _ in range(4)]
    # keep=3: the oldest is gone, the newest three remain.
    assert [path.name for path in await _listed(tmp_path)] == sorted(
        dump.name for dump in dumps[1:]
    )

    fresh = await dump_database(url, tmp_path, keep=1)
    assert [path.name for path in await _listed(tmp_path)] == [fresh.name]

    # keep=0 does not delete the dump it just wrote.
    kept_anyway = await dump_database(url, tmp_path, keep=0)
    assert kept_anyway.exists()
    assert [path.name for path in await _listed(tmp_path)] == [kept_anyway.name]


async def test_dump_names_ignore_url_query_options(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TLS and other URL options never enter dump names or the retention prefix.

    The filename prefix is the database name alone: a URL with ``?ssl=...``
    or ``?sslmode=...`` still yields ``<database>-<timestamp>.dump`` and shares
    the retention group with dumps taken before the option was set. Reusing
    the first dump's bytes keeps the test off the network for the option URLs.
    """
    await _require_matching_pg_toolchain(url)
    database = make_url(url).database
    assert database
    first = await dump_database(url, tmp_path)
    payload = tmp_path / "payload.bin"
    payload.write_bytes(first.read_bytes())
    monkeypatch.setenv(
        "NARRE_BACKUP_COMMAND",
        f"sh -c 'cat {shlex.quote(str(payload))} > {{file}}'",
    )

    with_ssl = await dump_database(f"{url}?ssl=require", tmp_path, keep=2)
    # The first TLS run retains the plain-URL dump still under the same
    # database prefix; only the second run's keep=2 evicts it.
    assert first.exists()
    assert [path.name for path in await _listed(tmp_path, "*.dump")] == sorted(
        [first.name, with_ssl.name]
    )
    with_sslmode = await dump_database(f"{url}?sslmode=verify-full", tmp_path, keep=2)

    for dump in (first, with_ssl, with_sslmode):
        assert dump.name.startswith(f"{database}-")
        assert dump.name.endswith(".dump")
        assert "?" not in dump.name
    # keep=2: each run kept itself and its predecessor, so the old dump under
    # the plain URL was matched by the TLS runs' retention group and evicted
    # only by the second run.
    assert [path.name for path in await _listed(tmp_path, "*.dump")] == sorted(
        [with_ssl.name, with_sslmode.name]
    )


def test_retention_helper_clamps_keep_to_one(tmp_path: Path) -> None:
    """The helper's own contract: ``keep`` never drops below one (#758).

    ``dump_database`` passes ``keep`` through; the helper floors it for every
    caller, so a direct caller meets the same contract. Zero must still mean
    "the dump just written", not ``dumps[-1:]`` — which evicts the wrong set.
    """
    database = "narrare_v2_migrations"
    written = tmp_path / f"{database}-20260104T000000000000.dump"
    older = [tmp_path / f"{database}-2026010{day}T00000000000{day}.dump" for day in range(1, 4)]
    for path in [written, *older]:
        path.write_bytes(b"a dump")
    for position, path in enumerate(older):
        utime(path, (1_000_000_000 + position, 1_000_000_000 + position))

    backup_module._retain_dumps(tmp_path, database, written, keep=0)  # pyright: ignore[reportPrivateUsage]  the direct-caller contract is the unit under test

    assert [path.name for path in tmp_path.iterdir()] == [written.name]


async def test_dump_reads_never_block_the_event_loop(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No synchronous ``Path.open`` under the dump directory runs on the loop thread (S7493).

    ``_accept_dump`` read the artifact's magic with a synchronous
    ``Path.open`` on the event-loop thread; the write and the acceptance
    probes already run in worker threads. The recording probe names the
    thread each open happens on, so the regression is the loop thread and
    not merely the presence of an ``open`` call. The dump's bytes and
    ``keep`` retention are asserted beside it: the read is offloaded, not
    dropped.
    """
    await _require_matching_pg_toolchain(url)
    database = url.rsplit("/", 1)[-1]
    stale = tmp_path / f"{database}-20200101T000000000000.dump"
    stale.write_bytes(b"an older dump")

    loop_thread = threading.get_ident()
    opens: list[tuple[str, int]] = []
    real_open = Path.open

    def _recording_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        # Scoped to tmp_path: Path.open is process-global, so unrelated
        # pytest/importlib reads make an unscoped recorder seed-dependent (#1193).
        if self.is_relative_to(tmp_path):
            opens.append((self.name, threading.get_ident()))
        return cast("IO[bytes]", real_open(self, *args, **kwargs))

    monkeypatch.setattr(Path, "open", _recording_open)

    dump = await dump_database(url, tmp_path, keep=1)

    # Snapshot before reading the dump back: ``read_bytes`` opens on the loop.
    during = list(opens)
    assert [name for name, thread in during if thread == loop_thread] == []
    assert dump.read_bytes()[:5] == b"PGDMP"
    # keep=1: the stale dump of this database was evicted, the fresh one stays.
    assert [path.name for path in await _listed(tmp_path)] == [dump.name]


async def test_cancellation_during_acceptance_waits_for_refusal_cleanup(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling during acceptance waits for the worker's cleanup before returning.

    ``_accept_dump`` runs in a non-cancellable worker thread. Cancelling the
    dump task must not finish while that worker can still unlink the refused
    file: the caller releases the migration advisory lock when the task ends,
    and a waiting migration that listed the file for retention would then
    fail on stat/unlink. The blocked accept worker proves the dump task stays
    pending until its cleanup finishes and only then propagates CancelledError.
    """
    dumps = tmp_path / "dumps"
    dumps.mkdir()
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"PGDMP refused")
    monkeypatch.setenv(
        "NARRE_BACKUP_COMMAND",
        f"sh -c 'cat {shlex.quote(str(payload))} > {{file}}'",
    )

    entered = threading.Event()
    release = threading.Event()
    cleaned = threading.Event()

    def _blocking_accept(artifact: Path, **_kwargs: object) -> None:
        entered.set()
        try:
            assert release.wait(timeout=10), "the test never released the refusing worker"
        finally:
            artifact.unlink(missing_ok=True)
            cleaned.set()
        raise BackupFailed("the acceptance refused the dump")

    monkeypatch.setattr(backup_module, "_accept_dump", _blocking_accept)

    task = asyncio.create_task(dump_database(url, dumps))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
            if task.done():
                break
        assert not task.done(), "dump_database finished before its acceptance worker cleaned up"
        assert not cleaned.is_set()
        # A second cancellation must not break the wait for the worker either.
        task.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
            if task.done():
                break
        assert not task.done(), "a second cancellation released before the worker cleaned up"
        assert not cleaned.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cleaned.is_set()
        assert list(dumps.glob("*.dump")) == []
    finally:
        release.set()
        if not task.done():
            with pytest.raises(asyncio.CancelledError):
                await task
        await asyncio.to_thread(cleaned.wait, 5)


async def test_cancellation_during_dump_waits_for_worker_and_removes_file(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling during the dump waits for its worker and removes its file.

    The dump subprocess runs in a non-cancellable worker thread. Cancelling the
    task must wait for that worker to finish, even across repeated
    cancellations, and an aborted run must not leave its unfinished ``--file``
    target behind: the next run's retention would count it and could evict a
    restorable backup. The worker's finished result is consumed; the
    cancellation still propagates once the cleanup is done.
    """
    dumps = tmp_path / "dumps"
    dumps.mkdir()
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    targets: list[Path] = []

    def _blocking_dump(
        command_line: list[str], partial: Path, **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        file = cast("Path", kwargs["file"])
        targets.append(file)
        entered.set()
        try:
            file.write_bytes(b"PGDMP unfinished")
            partial.write_bytes(b"unfinished stdout")
            assert release.wait(timeout=10), "the test never released the dump worker"
        finally:
            finished.set()
        return subprocess.CompletedProcess(command_line, 0)

    monkeypatch.setattr(backup_module, "_run_dump", _blocking_dump)

    task = asyncio.create_task(dump_database(url, dumps))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        assert len(targets) == 1
        task.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
            if task.done():
                break
        assert not task.done(), "dump_database finished before its dump worker stopped"
        assert not finished.is_set()
        task.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
            if task.done():
                break
        assert not task.done(), "a second cancellation released before the dump worker stopped"
        assert not finished.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()
        assert not targets[0].exists(), "the cancelled run left its unvalidated dump file behind"
        assert list(dumps.iterdir()) == []
    finally:
        release.set()
        if not task.done():
            with pytest.raises(asyncio.CancelledError):
                await task
        await asyncio.to_thread(finished.wait, 5)


async def test_cancellation_during_acceptance_removes_the_accepted_file(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling during acceptance must not leave the run's file behind.

    The worker can finish accepting the --file target while cancellation is
    pending; the run still ends with CancelledError, so its file must not
    remain eligible for the next run's retention.
    """
    dumps = tmp_path / "dumps"
    dumps.mkdir()
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"PGDMP accepted")
    monkeypatch.setenv(
        "NARRE_BACKUP_COMMAND",
        f"sh -c 'cat {shlex.quote(str(payload))} > {{file}}'",
    )

    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    targets: list[Path] = []

    def _blocking_accept(artifact: Path, **_kwargs: object) -> None:
        targets.append(artifact)
        entered.set()
        try:
            assert release.wait(timeout=10), "the test never released the accepting worker"
        finally:
            finished.set()

    monkeypatch.setattr(backup_module, "_accept_dump", _blocking_accept)

    task = asyncio.create_task(dump_database(url, dumps))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        assert len(targets) == 1
        assert targets[0].exists()
        task.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
            if task.done():
                break
        assert not task.done(), "dump_database finished before its accepting worker stopped"
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()
        assert not targets[0].exists(), "the cancelled run left its accepted dump file behind"
        assert list(dumps.iterdir()) == []
    finally:
        release.set()
        if not task.done():
            with pytest.raises(asyncio.CancelledError):
                await task
        await asyncio.to_thread(finished.wait, 5)


async def test_cancellation_during_dump_leaves_a_pre_existing_file_alone(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancellation cleanup removes only the file this run created.

    A dump filename that existed before the run (a collision at the same
    timestamp) is never this run's artifact to unlink, even when the run is
    cancelled.
    """
    dumps = tmp_path / "dumps"
    dumps.mkdir()
    database = make_url(url).database
    assert database
    component = backup_module._database_filename_component(database)  # pyright: ignore[reportPrivateUsage]
    existing = dumps / f"{component}-20260101T000000000000.dump"
    existing.write_bytes(b"a pre-existing dump")

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return datetime(2026, 1, 1, tzinfo=UTC)

    monkeypatch.setattr(backup_module, "datetime", _FixedDatetime)

    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def _blocking_dump(
        command_line: list[str], partial: Path, **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        entered.set()
        try:
            assert release.wait(timeout=10), "the test never released the dump worker"
        finally:
            finished.set()
        return subprocess.CompletedProcess(command_line, 0)

    monkeypatch.setattr(backup_module, "_run_dump", _blocking_dump)

    task = asyncio.create_task(dump_database(url, dumps))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
            if task.done():
                break
        assert not task.done(), "dump_database finished before its dump worker stopped"
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()
        assert existing.read_bytes() == b"a pre-existing dump"
        assert list(dumps.iterdir()) == [existing]
    finally:
        release.set()
        if not task.done():
            with pytest.raises(asyncio.CancelledError):
                await task
        await asyncio.to_thread(finished.wait, 5)


async def test_retention_counts_only_this_database(url: str, tmp_path: Path) -> None:
    """Retention evicts only the current database's dumps, never another stack's.

    ``keep`` used to count every ``*.dump`` in the directory by mtime: two
    stacks sharing a backup directory evicted each other's copies. The dump
    filename's prefix carries the database — retention filters to it before
    applying ``keep`` (CodeRabbit round 1, 2026-11-01).
    """
    await _require_matching_pg_toolchain(url)
    database = url.rsplit("/", 1)[-1]
    ours = [tmp_path / f"{database}-20260101T00000000000{i}.dump" for i in range(3)]
    theirs = [tmp_path / f"other_stack-20260101T00000000000{i}.dump" for i in range(2)]
    for path in [*ours, *theirs]:
        path.write_bytes(b"an older dump")
    for position, path in enumerate([*ours, *theirs]):
        utime(path, (1_000_000_000 + position, 1_000_000_000 + position))

    fresh = await dump_database(url, tmp_path, keep=3)

    kept = {path.name for path in await _listed(tmp_path)}
    assert kept == {fresh.name, ours[1].name, ours[2].name, theirs[0].name, theirs[1].name}
    assert ours[0].name not in kept  # our oldest was the one eviction
    for path in [*theirs, ours[1], ours[2]]:
        assert path.stat().st_mtime < fresh.stat().st_mtime  # untouched by this run


def test_retention_matches_only_the_exact_database_name(tmp_path: Path) -> None:
    """A hyphen inside another database's name never enters this retention group.

    ``books-`` used to prefix-match ``books-staging-<timestamp>.dump``, so
    enough backups of ``books`` could unlink every backup of the other
    database sharing the directory (finding 36 / PR #1536).
    """
    database = "books"
    written = tmp_path / "books-20260201T000000000001.dump"
    own = [tmp_path / f"books-2026010{day}T00000000000{day}.dump" for day in range(1, 4)]
    staging = [
        tmp_path / f"books-staging-2026010{day}T00000000000{day}.dump" for day in range(1, 4)
    ]
    for path in [*staging, *own]:
        path.write_bytes(b"a dump")
    written.write_bytes(b"a dump")
    for position, path in enumerate(staging):
        utime(path, (900_000_000 + position, 900_000_000 + position))
    for position, path in enumerate(own):
        utime(path, (1_000_000_000 + position, 1_000_000_000 + position))
    utime(written, (2_000_000_000, 2_000_000_000))

    backup_module._retain_dumps(tmp_path, database, written, keep=2)  # pyright: ignore[reportPrivateUsage]

    kept = {path.name for path in tmp_path.iterdir()}
    assert kept == {written.name, own[2].name, *(path.name for path in staging)}
    assert not own[0].exists()
    assert not own[1].exists()


def test_retention_includes_legacy_query_bearing_dumps(tmp_path: Path) -> None:
    """Existing ``books?ssl=require-<ts>.dump`` dumps join the same retention group.

    Installations that ran before query options left filenames still hold
    legacy query-bearing dumps; they must count toward ``keep`` and age out
    with the current dumps, while other databases' archives stay untouched
    (finding 36 / PR #1536).
    """
    database = "books"
    written = tmp_path / "books-20260106T000000000001.dump"
    legacy_keep = tmp_path / "books?ssl=require-20260105T000000000001.dump"
    legacy_old = tmp_path / "books?ssl=require-20260104T000000000001.dump"
    plain_old = tmp_path / "books-20260103T000000000001.dump"
    foreign = [
        tmp_path / "books-staging?ssl=require-20260107T000000000001.dump",
        tmp_path / "books-staging-20260107T000000000002.dump",
        tmp_path / "other-20260107T000000000003.dump",
    ]
    stamps = {
        legacy_old: 1_000_000_001,
        legacy_keep: 1_000_000_003,
        plain_old: 1_000_000_004,
        **{path: 1_500_000_000 + position for position, path in enumerate(foreign)},
        written: 2_000_000_000,
    }
    for path, stamp in stamps.items():
        path.write_bytes(b"a dump")
        utime(path, (stamp, stamp))

    # keep=3: written plus the two newest group entries; the oldest legacy
    # query-bearing dump ages out.
    backup_module._retain_dumps(tmp_path, database, written, keep=3)  # pyright: ignore[reportPrivateUsage]

    kept = {path.name for path in tmp_path.iterdir()}
    assert kept == {
        written.name,
        legacy_keep.name,
        plain_old.name,
        *(path.name for path in foreign),
    }

    # keep=2: the remaining legacy query-bearing dump is evicted too.
    backup_module._retain_dumps(tmp_path, database, written, keep=2)  # pyright: ignore[reportPrivateUsage]

    kept = {path.name for path in tmp_path.iterdir()}
    assert kept == {written.name, plain_old.name, *(path.name for path in foreign)}
    assert not legacy_keep.exists()


async def test_dump_name_encodes_database_into_one_safe_component(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database names with separators never become subpaths or collide.

    ``team/books`` and absolute-looking names are encoded into one
    filesystem-safe component directly inside the backup directory, ordinary
    names stay byte-identical, and names that would otherwise conflate stay
    distinct (finding 36 / PR #1536).
    """
    await _require_matching_pg_toolchain(url)
    seed = await dump_database(url, tmp_path / "seed")
    payload = tmp_path / "payload.bin"
    payload.write_bytes(seed.read_bytes())
    monkeypatch.setenv(
        "NARRE_BACKUP_COMMAND",
        f"sh -c 'cat {shlex.quote(str(payload))} > {{file}}'",
    )
    base_url = make_url(url)

    def _url_for(database: str) -> str:
        return base_url.set(database=database).render_as_string(hide_password=False)

    target = tmp_path / "dumps"
    escape_base = tmp_path / "outside"
    escape_base.mkdir()
    nested = await dump_database(_url_for("team/books"), target)
    escaped = await dump_database(_url_for(str(escape_base / "escaped")), target)
    ambiguous = await dump_database(_url_for("team%2Fbooks"), target)
    normal = await dump_database(_url_for("narrare"), target)

    assert [path for path in target.iterdir() if path.is_dir()] == []
    assert list(escape_base.iterdir()) == []
    for dump in (nested, escaped, ambiguous, normal):
        assert dump.parent == target
        assert dump.resolve().parent == target.resolve()
    assert nested.name.startswith("team%2Fbooks-")
    assert escaped.name.startswith("%2F")
    assert "/" not in escaped.name
    assert ambiguous.name.startswith("team%252Fbooks-")
    assert normal.name.startswith("narrare-")
    assert nested.name != ambiguous.name

    # Retention uses the same encoded component: a keep=1 dump of team/books
    # evicts only the earlier encoded dump of team/books.
    fresh = await dump_database(_url_for("team/books"), target, keep=1)
    kept = {path.name for path in target.iterdir()}
    assert kept == {fresh.name, escaped.name, ambiguous.name, normal.name}


async def test_concurrent_starts_migrate_once(url: str) -> None:
    """Two starts at once: the lock serialises them, both serve (review focus 3).

    The second caller waits on ``pg_advisory_lock`` and then finds head
    already reached — both return, and the version table holds exactly one
    row.
    """
    await drop_every_table(url)

    outcomes = await asyncio.gather(prepare_database(url), prepare_database(url))
    # Not observable here: both callers pass the same URL, so an env write
    # ordered against the lock would still leave the right value standing —
    # that race is named by review, not seen by this test.

    assert [outcome.to_revision for outcome in outcomes] == [head_revision(), head_revision()]
    assert {outcome.from_revision for outcome in outcomes} == {None, head_revision()}
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows: int | None = await connection.scalar(text("SELECT count(*) FROM alembic_version"))
            assert rows == 1
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# A data-carrying replay: the prompt revisions backfill
# ---------------------------------------------------------------------------

PROMPT_REVISIONS_PREDECESSOR = "b9108c98649d"
"""The head before the prompt revisions step, named as the replay's first stop."""


async def test_prompt_revisions_step_backfills_existing_overrides(url: str) -> None:
    """Every live override becomes one backfill revision, scope and hash intact.

    The gate replays real history over real rows: upgrade to the revision
    before prompt revisions, seed one global and one novel override with a
    known updated_at, upgrade to head. Each override then has exactly one
    revision carrying its own scope and content, stamped with the row's
    updated_at, hashed over the UTF-8 text alone.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), PROMPT_REVISIONS_PREDECESSOR)

    user_id, novel_id = uuid4(), uuid4()
    stamped = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                    "VALUES (:id, :user_id, 'Backfilled', now(), now())"
                ),
                {"id": novel_id, "user_id": user_id},
            )
            for scope_novel_id, content in ((None, "global words"), (novel_id, "novel words")):
                await connection.execute(
                    text(
                        "INSERT INTO prompt_templates "
                        "(id, user_id, novel_id, prompt_key, content, created_at, updated_at) "
                        "VALUES (:id, :user_id, :novel_id, 'chat.ask', :content, :at, :at)"
                    ),
                    {
                        "id": uuid4(),
                        "user_id": user_id,
                        "novel_id": scope_novel_id,
                        "content": content,
                        "at": stamped,
                    },
                )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT novel_id, source, content, content_hash, created_at "
                        "FROM prompt_revisions ORDER BY content"
                    )
                )
            ).all()
    finally:
        await engine.dispose()

    assert len(rows) == 2
    by_content = {row[2]: row for row in rows}
    for content, scope_novel_id in (("global words", None), ("novel words", novel_id)):
        row = by_content[content]
        assert row[0] == scope_novel_id
        assert row[1] == "backfill"
        assert row[3] == hashlib.sha256(content.encode()).hexdigest()
        assert row[4] == stamped


# ---------------------------------------------------------------------------
# A data-carrying replay: the prompt revisions backfill meets the series tier
# ---------------------------------------------------------------------------

PROMPT_REVISIONS_SERIES_STEP = "1223d8e4af11"
"""The series prompt tier revision: from here an override can be series-scoped."""


async def test_prompt_revisions_backfill_carries_every_scope_and_never_duplicates(
    url: str,
) -> None:
    """One baseline revision per override, in its own scope — and never two.

    The replay walks the merged history the way a real database meets it.
    First the table step alone (77416c1dce70): a database that stopped
    there holds a baseline an earlier build of that step wrote by hand.
    Then, past the series tier, a series override and a novel override
    join the global one. Upgrading to head must give every override
    exactly one baseline in its own scope: the hand-written one is not
    written a second time, and the series override is not filed under
    the global tier.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "77416c1dce70")

    user_id, novel_id, series_id = uuid4(), uuid4(), uuid4()
    stamped = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO prompt_templates "
                    "(id, user_id, novel_id, prompt_key, content, created_at, updated_at) "
                    "VALUES (:id, :user_id, NULL, 'chat.ask', 'global words', :at, :at)"
                ),
                {"id": uuid4(), "user_id": user_id, "at": stamped},
            )
            # What the first build of the table step left behind.
            await connection.execute(
                text(
                    "INSERT INTO prompt_revisions (id, user_id, novel_id, prompt_key, "
                    "content, content_hash, source, created_at) "
                    "VALUES (:id, :user_id, NULL, 'chat.ask', 'global words', "
                    ":hash, 'backfill', :at)"
                ),
                {
                    "id": uuid4(),
                    "user_id": user_id,
                    "hash": hashlib.sha256(b"global words").hexdigest(),
                    "at": stamped,
                },
            )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), PROMPT_REVISIONS_SERIES_STEP)

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO series (id, user_id, title, created_at, updated_at) "
                    "VALUES (:id, :user_id, 'Echo', now(), now())"
                ),
                {"id": series_id, "user_id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                    "VALUES (:id, :user_id, 'Band', now(), now())"
                ),
                {"id": novel_id, "user_id": user_id},
            )
            for scope_novel_id, scope_series_id, content in (
                (novel_id, None, "novel words"),
                (None, series_id, "series words"),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO prompt_templates (id, user_id, novel_id, series_id, "
                        "prompt_key, content, created_at, updated_at) "
                        "VALUES (:id, :user_id, :novel_id, :series_id, 'chat.ask', "
                        ":content, now(), now())"
                    ),
                    {
                        "id": uuid4(),
                        "user_id": user_id,
                        "novel_id": scope_novel_id,
                        "series_id": scope_series_id,
                        "content": content,
                    },
                )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text("SELECT novel_id, series_id, source, content FROM prompt_revisions")
                )
            ).all()
    finally:
        await engine.dispose()

    assert len(rows) == 3
    assert {tuple(row) for row in rows} == {
        (None, None, "backfill", "global words"),
        (novel_id, None, "backfill", "novel words"),
        (None, series_id, "backfill", "series words"),
    }
    assert await _models_diff(url) == []
    assert await _version_row(url) == head_revision()


# ---------------------------------------------------------------------------
# A data-carrying replay: the series lifecycle step (Contract 2.6 Task 1)
# ---------------------------------------------------------------------------

SERIES_LIFECYCLE_PREDECESSOR = "bed4cdecd2b1"
"""The head the series lifecycle step grows from (Decision 4 = A)."""


def _refused_index(error: IntegrityError) -> str | None:
    """The violated unique index's name, as the driver reported it.

    The sqlstate helper's shape: SQLAlchemy's asyncpg adapter leaves the
    diagnostics on the original cause, and PostgreSQL names the index
    there — ``uq_novels_series_volume`` is a plain unique index, not a
    constraint, so the catalog's constraint lists stay silent about it.
    """
    for candidate in (error.orig, getattr(error.orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str):
            return name
    return None


async def test_series_lifecycle_revision_deduplicates_volumes_and_refuses_downgrade(
    url: str,
) -> None:
    """Legacy duplicate volumes dedupe by age; the index then refuses new ones.

    The gate replays real history over real rows: upgrade to the head before
    this step, seed one series whose two books both claim volume 1 (plus a
    volume 3 and a second series with its own volume 1), upgrade to head.
    The earlier ``created_at`` keeps 1, the later book's number becomes
    NULL, the other series is untouched, the series row gains its
    description (NULL) and an ``updated_at`` backfilled from ``created_at``,
    a fresh duplicate insert is refused by ``uq_novels_series_volume``, and
    the revision's downgrade carries the house refusal.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), SERIES_LIFECYCLE_PREDECESSOR)

    user_id, series_id, other_series_id = uuid4(), uuid4(), uuid4()
    earliest, later, third, foreign = uuid4(), uuid4(), uuid4(), uuid4()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": user_id},
            )
            for row_id, title, stamp in (
                (series_id, "Echo", datetime(2026, 1, 1, 10, tzinfo=UTC)),
                (other_series_id, "Andere Reihe", datetime(2026, 1, 1, 10, tzinfo=UTC)),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO series (id, user_id, title, created_at) "
                        "VALUES (:id, :user_id, :title, :stamp)"
                    ),
                    {"id": row_id, "user_id": user_id, "title": title, "stamp": stamp},
                )
            for novel_id, title, owner_series, volume, stamp in (
                (earliest, "Früher Band", series_id, 1, datetime(2026, 1, 1, 10, tzinfo=UTC)),
                (later, "Später Band", series_id, 1, datetime(2026, 1, 2, 10, tzinfo=UTC)),
                (third, "Dritter Band", series_id, 3, datetime(2026, 1, 3, 10, tzinfo=UTC)),
                (foreign, "Fremder Band", other_series_id, 1, datetime(2026, 1, 4, 10, tzinfo=UTC)),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO novels (id, user_id, title, series_id,"
                        " series_volume, created_at, updated_at)"
                        " VALUES (:id, :user_id, :title, :series_id, :volume, :stamp, :stamp)"
                    ),
                    {
                        "id": novel_id,
                        "user_id": user_id,
                        "title": title,
                        "series_id": owner_series,
                        "volume": volume,
                        "stamp": stamp,
                    },
                )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            volumes = {
                str(novel_id): volume
                for novel_id, volume in (
                    await connection.execute(text("SELECT id, series_volume FROM novels"))
                ).all()
            }
            description, created_at, updated_at = (
                await connection.execute(
                    text("SELECT description, created_at, updated_at FROM series WHERE id = :id"),
                    {"id": series_id},
                )
            ).one()
        # The unique index refuses a new duplicate outright.
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO novels (id, user_id, title, series_id,"
                        " series_volume, created_at, updated_at)"
                        " VALUES (:id, :user_id, 'Duplikat', :series_id, 1, now(), now())"
                    ),
                    {"id": uuid4(), "user_id": user_id, "series_id": series_id},
                )
        except IntegrityError as duplicate:
            assert _refused_index(duplicate) == "uq_novels_series_volume"
        else:
            raise AssertionError("a duplicate series volume landed past the unique index")
    finally:
        await engine.dispose()

    assert volumes[str(earliest)] == 1
    assert volumes[str(later)] is None
    assert volumes[str(third)] == 3
    assert volumes[str(foreign)] == 1
    assert description is None
    assert updated_at == created_at
    assert await _models_diff(url) == []

    revision = ScriptDirectory.from_config(default_config()).get_revision(head_revision())
    assert revision is not None
    with pytest.raises(RuntimeError) as refused:
        revision.module.downgrade()
    assert "downgrade is not supported" in str(refused.value)
    assert "pre-migration dump" in str(refused.value)
    assert await _version_row(url) == head_revision()


# ---------------------------------------------------------------------------
# A data-carrying replay: entities learn series canon (Contract 2.6 Task 2)
# ---------------------------------------------------------------------------

SERIES_CANON_PREDECESSOR = "801cee179ec9"
"""The revision before the series-canon step, named as the replay's first
stop (the atelier-step precedent): what the test is about is exactly what
lies between the two upgrades — a legacy novel-owned entity carried over
the XOR schema untouched, and the new constraints standing at head."""


async def test_entities_series_canon_constraints_and_no_downgrade(url: str) -> None:
    """Legacy entities survive; the XOR, override and RESTRICT rules stand.

    The gate replays real history over real rows: upgrade to the head before
    this step, seed a user, a series, a linked novel and one legacy
    novel-owned entity, upgrade to head. The legacy row keeps its novel
    owner (``series_id``/``overrides_entity_id`` NULL). Then each new rule
    refuses its own insert in its own transaction: both owners NULL and
    both set (``ck_entities_exact_owner``), a series-owned override
    (``ck_entities_override_is_novel_scoped``), a self-override
    (``ck_entities_no_self_override``), a second overlay of one canon in
    one novel (``uq_entities_one_override_per_novel_canon``), and a raw
    ``DELETE FROM series`` while canon stands (``ON DELETE RESTRICT``).
    The revision's downgrade carries the house refusal.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), SERIES_CANON_PREDECESSOR)

    user_id, series_id, novel_id = uuid4(), uuid4(), uuid4()
    legacy_id, canon_id, overlay_id = uuid4(), uuid4(), uuid4()
    entity_sql = (
        "INSERT INTO entities (id, user_id, novel_id, series_id, overrides_entity_id,"
        " name, type, content, aliases, tags, search_text, created_at, updated_at)"
        " VALUES (:id, :user_id, :novel_id, :series_id, :overrides_entity_id, 'X',"
        " 'generic', '', '[]'::jsonb, '[]'::jsonb, 'x', now(), now())"
    )
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO series (id, user_id, title, created_at, updated_at)"
                    " VALUES (:id, :user_id, 'Echo', now(), now())"
                ),
                {"id": series_id, "user_id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, series_id, series_volume,"
                    " created_at, updated_at)"
                    " VALUES (:id, :user_id, 'Band Eins', :series_id, 1, now(), now())"
                ),
                {"id": novel_id, "user_id": user_id, "series_id": series_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO entities (id, user_id, novel_id, name, type, content,"
                    " aliases, tags, search_text, created_at, updated_at)"
                    " VALUES (:id, :user_id, :novel_id, 'Alt', 'generic', '',"
                    " '[]'::jsonb, '[]'::jsonb, 'alt', now(), now())"
                ),
                {"id": legacy_id, "user_id": user_id, "novel_id": novel_id},
            )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            legacy = (
                await connection.execute(
                    text(
                        "SELECT novel_id, series_id, overrides_entity_id FROM entities"
                        " WHERE id = :id"
                    ),
                    {"id": legacy_id},
                )
            ).one()
            # The valid shapes land: one series canon row, one overlay of it.
            await connection.execute(
                text(entity_sql),
                {
                    "id": canon_id,
                    "user_id": user_id,
                    "novel_id": None,
                    "series_id": series_id,
                    "overrides_entity_id": None,
                },
            )
            await connection.execute(
                text(entity_sql),
                {
                    "id": overlay_id,
                    "user_id": user_id,
                    "novel_id": novel_id,
                    "series_id": None,
                    "overrides_entity_id": canon_id,
                },
            )
        assert tuple(legacy) == (novel_id, None, None)

        async def refused(label: str, sql: str, params: dict[str, object], expected: str) -> None:
            try:
                async with engine.begin() as connection:
                    await connection.execute(text(sql), params)
            except IntegrityError as violation:
                assert _refused_index(violation) == expected
                return
            raise AssertionError(f"{label} landed past the entities canon constraints")

        base: dict[str, object] = {
            "user_id": user_id,
            "novel_id": None,
            "series_id": None,
            "overrides_entity_id": None,
        }
        await refused(
            "an ownerless entity",
            entity_sql,
            {**base, "id": uuid4()},
            "ck_entities_exact_owner",
        )
        await refused(
            "a doubly-owned entity",
            entity_sql,
            {**base, "id": uuid4(), "novel_id": novel_id, "series_id": series_id},
            "ck_entities_exact_owner",
        )
        await refused(
            "a series-owned override",
            entity_sql,
            {**base, "id": uuid4(), "series_id": series_id, "overrides_entity_id": canon_id},
            "ck_entities_override_is_novel_scoped",
        )
        self_id = uuid4()
        await refused(
            "a self-override",
            entity_sql,
            {**base, "id": self_id, "novel_id": novel_id, "overrides_entity_id": self_id},
            "ck_entities_no_self_override",
        )
        await refused(
            "a second overlay of one canon in one novel",
            entity_sql,
            {**base, "id": uuid4(), "novel_id": novel_id, "overrides_entity_id": canon_id},
            "uq_entities_one_override_per_novel_canon",
        )
        await refused(
            "a raw series delete while canon stands",
            "DELETE FROM series WHERE id = :series_id",
            {"series_id": series_id},
            "fk_entities_series_id_series",
        )
    finally:
        await engine.dispose()

    assert await _models_diff(url) == []

    revision = ScriptDirectory.from_config(default_config()).get_revision(head_revision())
    assert revision is not None
    with pytest.raises(RuntimeError) as refused_downgrade:
        revision.module.downgrade()
    assert "downgrade is not supported" in str(refused_downgrade.value)
    assert "pre-migration dump" in str(refused_downgrade.value)
    assert await _version_row(url) == head_revision()


# ---------------------------------------------------------------------------
# A data-carrying replay: prompt templates learn the series tier
# (Contract 2.6 Task 5)
# ---------------------------------------------------------------------------

SERIES_PROMPT_PREDECESSOR = "0fdc2c2a5156"
"""The head before the series prompt tier step (the entities canon step):
the replay upgrades from exactly there, so what the test is about is one
revision — the series tier, its scope check, and the voice flag."""


async def test_series_prompt_tier_constraints_and_no_downgrade(url: str) -> None:
    """Legacy rows survive; the scope check and partial uniques stand.

    The gate replays real history over real rows: upgrade to the head
    before this step, seed a user, a series, a linked novel and one
    legacy global override, upgrade to head. The legacy novel gains
    ``inherit_series_voice = True`` and the legacy override stays
    global. Then each new rule refuses its own insert in its own
    transaction: both scopes at once
    (``ck_prompt_templates_at_most_one_scope``), a second series-scoped
    row for one key (``uq_prompt_templates_series_scope``), and a second
    global row (``uq_prompt_templates_one_global_per_key``) — while one
    series row, one novel row and one global row for the same key stand
    side by side. The revision's downgrade carries the house refusal.
    """
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), SERIES_PROMPT_PREDECESSOR)

    user_id, series_id, novel_id, legacy_row_id = uuid4(), uuid4(), uuid4(), uuid4()
    prompt_sql = (
        "INSERT INTO prompt_templates (id, user_id, novel_id, series_id, prompt_key,"
        " content, created_at, updated_at)"
        " VALUES (:id, :user_id, :novel_id, :series_id, :prompt_key, 'x', now(), now())"
    )
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                {"id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO series (id, user_id, title, created_at, updated_at)"
                    " VALUES (:id, :user_id, 'Echo', now(), now())"
                ),
                {"id": series_id, "user_id": user_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO novels (id, user_id, title, series_id, series_volume,"
                    " created_at, updated_at)"
                    " VALUES (:id, :user_id, 'Band Eins', :series_id, 1, now(), now())"
                ),
                {"id": novel_id, "user_id": user_id, "series_id": series_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO prompt_templates (id, user_id, novel_id, prompt_key,"
                    " content, created_at, updated_at)"
                    " VALUES (:id, :user_id, NULL, 'writing.continuation', 'legacy', now(), now())"
                ),
                {"id": legacy_row_id, "user_id": user_id},
            )
    finally:
        await engine.dispose()

    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            inherit, legacy = (
                (
                    await connection.execute(
                        text("SELECT inherit_series_voice FROM novels WHERE id = :id"),
                        {"id": novel_id},
                    )
                ).one(),
                (
                    await connection.execute(
                        text(
                            "SELECT novel_id, series_id, content FROM prompt_templates"
                            " WHERE id = :id"
                        ),
                        {"id": legacy_row_id},
                    )
                ).one(),
            )
            # The series FK is the delete backstop (migration 1223d8e4af11):
            # a series delete takes its override rows with it.
            cascade: str | None = await connection.scalar(
                text(
                    "SELECT confdeltype FROM pg_constraint "
                    "WHERE conname = 'fk_prompt_templates_series_id_series'"
                )
            )
            # The three scopes of one key stand side by side.
            base: dict[str, object] = {
                "user_id": user_id,
                "prompt_key": "writing.continuation",
                "novel_id": None,
                "series_id": None,
            }
            await connection.execute(
                text(prompt_sql),
                {**base, "id": uuid4(), "series_id": series_id},
            )
            await connection.execute(
                text(prompt_sql),
                {**base, "id": uuid4(), "novel_id": novel_id},
            )
        assert inherit[0] is True
        assert tuple(legacy) == (None, None, "legacy")
        assert cascade == b"c"  # pg_constraint's code for CASCADE (a bytea char)

        async def refused(label: str, params: dict[str, object], expected: str) -> None:
            try:
                async with engine.begin() as connection:
                    await connection.execute(text(prompt_sql), params)
            except IntegrityError as violation:
                assert _refused_index(violation) == expected
                return
            raise AssertionError(f"{label} landed past the prompt tier constraints")

        await refused(
            "a doubly-scoped override",
            {**base, "id": uuid4(), "novel_id": novel_id, "series_id": series_id},
            "ck_prompt_templates_at_most_one_scope",
        )
        await refused(
            "a second series-scoped override for one key",
            {**base, "id": uuid4(), "series_id": series_id},
            "uq_prompt_templates_series_scope",
        )
        await refused(
            "a second global override for one key",
            {**base, "id": uuid4()},
            "uq_prompt_templates_one_global_per_key",
        )
    finally:
        await engine.dispose()

    assert await _models_diff(url) == []

    revision = ScriptDirectory.from_config(default_config()).get_revision(head_revision())
    assert revision is not None
    with pytest.raises(RuntimeError) as refused_downgrade:
        revision.module.downgrade()
    assert "downgrade is not supported" in str(refused_downgrade.value)
    assert "pre-migration dump" in str(refused_downgrade.value)
    assert await _version_row(url) == head_revision()
