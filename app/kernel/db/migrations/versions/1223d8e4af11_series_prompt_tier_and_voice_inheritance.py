"""series prompt tier and voice inheritance

Contract 2.6 Task 5: the shared ``prompt_templates`` table learns its
third scope. ``series_id`` joins ``novel_id`` as the middle tier of the
override chain (novel -> series -> global -> bundled), ``CASCADE`` on
series delete — a series going away takes its overrides with it, the
volumes and their own rows stand. ``ck_prompt_templates_at_most_one_scope``
is the database's word that a row lives in at most one scope. The
global partial index tightens to ``novel_id IS NULL AND series_id IS
NULL`` so a series row is never the global tier, and
``uq_prompt_templates_series_scope`` is the one-row-per-key word for
the series tier, the global index's twin.

``novels.inherit_series_voice`` is the per-volume opt-out: default
``True`` (the server default carries every legacy row), and the
continuation render carries the series tier only while it stands.
Decision #2 = B (Contract 2.3's ``VoiceProfile`` has not landed): no
voice column beyond this flag — the prompt tier plus the flag are the
clean seam 2.3 binds to when it lands.

Every legacy row already stands global (both scopes NULL) or
novel-scoped (``series_id`` NULL): the upgrade carries real overrides
over real rows without rewriting any of them.

Hand-written (2026-12-15): ``just db-revision`` refuses here with
"Target database is not up to date" — the development database stands
behind this history's head, the same refusal Tasks 1-2 met. The replay
gate (``test_series_prompt_tier_constraints_and_no_downgrade`` plus the
models diff) verifies this file against the models.

Revision ID: 1223d8e4af11
Revises: 0fdc2c2a5156
Create Date: 2026-12-15 00:00:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "1223d8e4af11"
down_revision: str | Sequence[str] | None = "0fdc2c2a5156"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The per-volume voice opt-out: server-defaulted true, so every
    # legacy novel inherits its series' voice from the upgrade on.
    op.add_column(
        "novels",
        sa.Column(
            "inherit_series_voice",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )
    # The series scope on prompt overrides (Decision 2 = B): CASCADE,
    # so deleting a series takes its override rows with it.
    op.add_column("prompt_templates", sa.Column("series_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_prompt_templates_series_id_series"),
        "prompt_templates",
        "series",
        ["series_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_prompt_templates_series_id", "prompt_templates", ["series_id"], unique=False
    )
    # At most one scope per row, decided by the database. op.f: the
    # name is the convention's own rendering already — the model
    # declares the suffix and the convention prefixes it, so this DDL
    # must not gain a second prefix (the entities-check precedent).
    op.create_check_constraint(
        op.f("ck_prompt_templates_at_most_one_scope"),
        "prompt_templates",
        "novel_id IS NULL OR series_id IS NULL",
    )
    # The global tier tightens to scope-less rows, and the series tier
    # gains its own one-row-per-key partial index.
    op.drop_index("uq_prompt_templates_one_global_per_key", table_name="prompt_templates")
    op.create_index(
        "uq_prompt_templates_one_global_per_key",
        "prompt_templates",
        ["user_id", "prompt_key"],
        unique=True,
        postgresql_where=sa.text("novel_id IS NULL AND series_id IS NULL"),
    )
    op.create_index(
        "uq_prompt_templates_series_scope",
        "prompt_templates",
        ["user_id", "series_id", "prompt_key"],
        unique=True,
        postgresql_where=sa.text("series_id IS NOT NULL"),
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    Design D6 / ADR-103 — the history never runs destructive DDL downward;
    restore the dump ``prepare_database`` took before the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
