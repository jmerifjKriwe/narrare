"""llm usage privacy: anonymous buckets, run snapshots, slim marks, book jobs

One transactional upgrade replaces the per-call ``llm_calls`` audit with
anonymous daily usage buckets and an opaque attempt-key ledger, adds the
per-run usage snapshot columns and the profile failure mark, backfills them
from the legacy rows, aggregates and deletes ``llm_calls``, removes
legacy orphan book jobs, and scrubs legacy failed book-related AI job error
text that could retain rejected model-answer excerpts. The downgrade refuses:
the deleted per-call texts
cannot be reconstructed from aggregates; the pre-migration dump is the way
back (ADR-103). The upgrade also refuses Alembic offline (``--sql``) mode:
the data backfills and moves need a live connection, and DDL-only SQL would
drop ``llm_calls`` without preserving its rows.

The models carry the same changes in the same commit
(``app/kernel/llm/models.py``,
``app/capabilities/knowledge/models.py``), so the models-vs-history gate
stays equal.

Revision ID: b7e4c1a9f203
Revises: dd4b8de714ac
Create Date: 2026-12-24 22:00:00.000000

"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import context, op
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

revision: str = "b7e4c1a9f203"
down_revision: str | Sequence[str] | None = "dd4b8de714ac"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL_BATCH = 5_000
_MOVE_BATCH = 10_000


def backfill_run_snapshots(connection: Connection) -> None:
    """Recompute every run's strict usage snapshot from legacy calls.

    Batched by ``(created_at, id)``, 5,000 runs per statement. The values
    are recomputed idempotently on a second execution.
    """
    from datetime import UTC, datetime
    from uuid import UUID

    last_created = datetime.min.replace(tzinfo=UTC)
    last_id = UUID(int=0)
    query = """
        WITH batch AS (
            SELECT r.id, r.user_id, r.job_id,
                COUNT(c.id) AS calls,
                COUNT(c.id) FILTER (
                    WHERE c.status <> 'ok' OR c.error_code IS NOT NULL
                ) AS errors,
                CASE WHEN COUNT(c.id) > 0
                          AND COUNT(c.input_tokens) = COUNT(c.id)
                     THEN SUM(c.input_tokens) END AS input_tokens,
                CASE WHEN COUNT(c.id) > 0
                          AND COUNT(c.output_tokens) = COUNT(c.id)
                     THEN SUM(c.output_tokens) END AS output_tokens,
                CASE WHEN COUNT(c.id) > 0
                          AND COUNT(c.cost_usd) = COUNT(c.id)
                     THEN SUM(c.cost_usd) END AS cost_usd,
                CASE WHEN COUNT(c.id) > 0 THEN SUM(c.latency_ms) END AS latency_ms
            FROM analysis_runs r
            LEFT JOIN llm_calls c
              ON c.user_id = r.user_id
             AND (c.run_id = r.id
                  OR (c.run_id IS NULL AND c.job_id = r.job_id))
            WHERE (r.created_at, r.id) > (:last_created, :last_id)
            GROUP BY r.id
            ORDER BY r.created_at, r.id
            LIMIT :limit
        ),
        updated AS (
            UPDATE analysis_runs r
            SET usage_calls = b.calls,
                usage_errors = b.errors,
                usage_input_tokens = b.input_tokens,
                usage_output_tokens = b.output_tokens,
                usage_cost_usd = b.cost_usd,
                usage_latency_ms = b.latency_ms
            FROM batch b
            WHERE r.id = b.id
            RETURNING r.created_at, r.id
        )
        SELECT created_at, id FROM updated ORDER BY created_at, id
    """
    while True:
        rows = connection.execute(
            text(query),
            {"last_created": last_created, "last_id": last_id, "limit": _BACKFILL_BATCH},
        ).all()
        if not rows:
            break
        last_created, last_id = rows[-1]


def backfill_profile_marks(connection: Connection) -> None:
    """Backfill each profile's mark from its newest legacy call row only."""
    connection.execute(
        text(
            """
            UPDATE provider_profiles p
            SET last_error_code = newest.error_code,
                last_error_at = newest.created_at
            FROM (
                SELECT DISTINCT ON (user_id, profile_id)
                    user_id, profile_id, status, error_code, created_at
                FROM llm_calls
                WHERE profile_id IS NOT NULL
                ORDER BY user_id, profile_id, created_at DESC, id DESC
            ) newest
            WHERE p.id = newest.profile_id
              AND p.user_id = newest.user_id
              AND newest.status = 'error'
              AND newest.error_code IS NOT NULL
            """
        )
    )


def move_legacy_calls(connection: Connection, batch_size: int = _MOVE_BATCH) -> int:
    """Move legacy calls into additive daily buckets, batched and idempotent.

    Each batch deletes exactly the rows it aggregates and upserts additively
    into ``llm_usage_daily``. Running it on an empty ``llm_calls`` table adds
    no rows and changes nothing. Returns the number of daily bucket groups
    upserted, not the number of legacy rows deleted.
    """
    query = """
        WITH moved AS (
            DELETE FROM llm_calls
            WHERE id IN (
                SELECT id FROM llm_calls
                ORDER BY created_at, id
                LIMIT :limit
            )
            RETURNING user_id,
                      (created_at AT TIME ZONE 'UTC')::date AS day,
                      task_key, provider_kind, model, status,
                      input_tokens, output_tokens, cost_usd
        )
        INSERT INTO llm_usage_daily (
            user_id, day, task_key, provider_kind, model,
            calls, errors, input_tokens, input_tokens_unknown,
            output_tokens, output_tokens_unknown, cost_usd, priced_calls
        )
        SELECT user_id, day, task_key, provider_kind, model,
            COUNT(*),
            COUNT(*) FILTER (WHERE status = 'error'),
            COALESCE(SUM(input_tokens), 0),
            COUNT(*) FILTER (WHERE input_tokens IS NULL),
            COALESCE(SUM(output_tokens), 0),
            COUNT(*) FILTER (WHERE output_tokens IS NULL),
            COALESCE(SUM(cost_usd), 0.0),
            COUNT(cost_usd)
        FROM moved
        GROUP BY user_id, day, task_key, provider_kind, model
        ON CONFLICT (user_id, day, task_key, provider_kind, model)
        DO UPDATE SET
            calls = llm_usage_daily.calls + EXCLUDED.calls,
            errors = llm_usage_daily.errors + EXCLUDED.errors,
            input_tokens = llm_usage_daily.input_tokens + EXCLUDED.input_tokens,
            input_tokens_unknown = llm_usage_daily.input_tokens_unknown
                + EXCLUDED.input_tokens_unknown,
            output_tokens = llm_usage_daily.output_tokens + EXCLUDED.output_tokens,
            output_tokens_unknown = llm_usage_daily.output_tokens_unknown
                + EXCLUDED.output_tokens_unknown,
            cost_usd = llm_usage_daily.cost_usd + EXCLUDED.cost_usd,
            priced_calls = llm_usage_daily.priced_calls + EXCLUDED.priced_calls
        RETURNING 1
    """
    moved_total = 0
    while True:
        rows = connection.execute(text(query), {"limit": int(batch_size)}).all()
        if not rows:
            break
        moved_total += len(rows)
    return moved_total


def delete_orphan_book_jobs(connection: Connection) -> None:
    """Delete legacy job rows whose book or legacy chapter no longer exists."""
    connection.execute(
        text(
            """
            DELETE FROM jobs j
            WHERE j.user_id IS NOT NULL
              AND (
                (j.payload->>'novel_id' IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM novels n
                    WHERE n.user_id = j.user_id
                      AND n.id::text = j.payload->>'novel_id'
                ))
                OR (
                    j.payload->>'novel_id' IS NULL
                    AND j.payload->>'chapter_id' IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1 FROM chapters c
                        WHERE c.user_id = j.user_id
                          AND c.id::text = j.payload->>'chapter_id'
                    )
                )
              )
            """
        )
    )


def scrub_book_job_errors(connection: Connection) -> None:
    """Replace legacy failed book-related AI job errors with a safe sentence.

    Older knowledge jobs could persist a rejected answer excerpt through the
    parse error on ``jobs.error``. Only the error text changes; status,
    progress, retry count, payload and result stay as they were. Non-book jobs
    keep their error text.
    """
    connection.execute(
        text(
            """
            UPDATE jobs
            SET error = 'AI job failed; error details were not retained.'
            WHERE error IS NOT NULL
              AND (
                payload->>'novel_id' IS NOT NULL
                OR payload->>'chapter_id' IS NOT NULL
                OR payload->>'task_key' IN (
                    'knowledge.extract-entities', 'knowledge.check-consistency'
                )
              )
            """
        )
    )


def upgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError(
            "b7e4c1a9f203 is a data migration and requires an online connection; "
            "Alembic offline (--sql) mode is refused because it would drop llm_calls "
            "without moving its rows. Take a pre-migration dump and run an online upgrade."
        )
    op.create_table(
        "llm_usage_daily",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("task_key", sa.String(length=100), nullable=False),
        sa.Column("provider_kind", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("calls", sa.Integer(), server_default="0", nullable=False),
        sa.Column("errors", sa.Integer(), server_default="0", nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("input_tokens_unknown", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("output_tokens_unknown", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost_usd", sa.Float(), server_default="0", nullable=False),
        sa.Column("priced_calls", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_llm_usage_daily_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id",
            "day",
            "task_key",
            "provider_kind",
            "model",
            name=op.f("pk_llm_usage_daily"),
        ),
    )
    op.create_table(
        "llm_attempt_keys",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_llm_attempt_keys_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("attempt_id", name=op.f("pk_llm_attempt_keys")),
    )
    op.create_index(
        op.f("ix_llm_attempt_keys_user_id"), "llm_attempt_keys", ["user_id"], unique=False
    )
    op.create_index(
        "ix_llm_attempt_keys_created_at", "llm_attempt_keys", ["created_at"], unique=False
    )
    op.add_column(
        "analysis_runs",
        sa.Column("usage_calls", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "analysis_runs",
        sa.Column("usage_errors", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("analysis_runs", sa.Column("usage_input_tokens", sa.BigInteger(), nullable=True))
    op.add_column("analysis_runs", sa.Column("usage_output_tokens", sa.BigInteger(), nullable=True))
    op.add_column("analysis_runs", sa.Column("usage_cost_usd", sa.Float(), nullable=True))
    op.add_column("analysis_runs", sa.Column("usage_latency_ms", sa.Integer(), nullable=True))
    op.add_column(
        "provider_profiles", sa.Column("last_error_code", sa.String(length=40), nullable=True)
    )
    op.add_column(
        "provider_profiles",
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
    )

    connection = op.get_bind()
    backfill_run_snapshots(connection)
    backfill_profile_marks(connection)
    move_legacy_calls(connection)
    delete_orphan_book_jobs(connection)
    scrub_book_job_errors(connection)
    op.drop_table("llm_calls")


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    ADR-103: the history never runs destructive DDL downward; the deleted
    per-call rows and their texts cannot be reconstructed from aggregates.
    Restore the dump ``prepare_database`` took before this upgrade.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
