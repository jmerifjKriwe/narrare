"""The migration history's read side, and the one function that writes it.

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
The comparison's table set: ``register_models`` imports every model module
for its registration side effect — ``env.py``, ``reset_schema`` and the
comparisons call it, so no caller's import graph is a hidden precondition.
The bootstrap compares an unversioned database against the *baseline*
revision's replayed schema (reflected from a per-target scratch database on
the same server), then against the models at head, and stamps whichever it
matches — the baseline or head (CodeRabbit round 1 and its fix, 2026-11-01);
the equality gate compares against the models' metadata.
"""

from alembic import command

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
    REQUIRED_EXTENSIONS,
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
)

__all__ = [
    "ALEMBIC_INI",
    "DUPLICATE_CATALOG",
    "INSUFFICIENT_PRIVILEGE",
    "REQUIRED_EXTENSIONS",
    "UNDEFINED_TABLE",
    "MigrationOutcome",
    "MigrationRefused",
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
    "missing_extensions",
    "prepare_database",
    "register_models",
]
