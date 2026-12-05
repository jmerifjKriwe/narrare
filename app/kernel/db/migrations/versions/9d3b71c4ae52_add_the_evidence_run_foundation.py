"""add the evidence run foundation

The run record (spec §6, PR 1 of the evidence and run foundation wave): three
new tables and three nullable columns, additive only, no data move.

- ``source_versions`` — the stored texts a run read: immutable, deduplicated
  by ``(user_id, scene_id, content_hash)``. ``scene_id`` is a value, no FK:
  a scene delete leaves its versions (Q2).
- ``analysis_runs`` — one analysis's durable record. ``job_id`` is unique
  and carries no FK: one job drives at most one run, and the run outlives
  the lane's row, the audit row's own pattern.
- ``run_sources`` — the link: which versions a run read, the pair its
  primary key.

``llm_calls`` gains ``job_id`` and ``run_id`` as plain values (no FK), and
``consistency_findings`` gains ``run_id`` the same way — NULL is the legacy
marker for rows filed before this wave. Nothing existing is rewritten.

The models carry the same change in the same commit
(``app/capabilities/knowledge/models.py``, ``app/kernel/llm/models.py``,
``app/kernel/contracts/knowledge.py``), so the models-vs-history gate stays
equal. ADR-103:197-199: the history never runs destructive DDL downward, and
this revision is additive in one direction only.

Revision ID: 9d3b71c4ae52
Revises: 708f7c779277
Create Date: 2026-12-03 09:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "9d3b71c4ae52"
down_revision: str | Sequence[str] | None = "708f7c779277"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "source_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("novel_id", sa.Uuid(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_source_versions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["novel_id"],
            ["novels.id"],
            name=op.f("fk_source_versions_novel_id_novels"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_versions")),
        sa.UniqueConstraint(
            "user_id",
            "scene_id",
            "content_hash",
            name=op.f("uq_source_versions_user_id_scene_id_content_hash"),
        ),
    )
    op.create_index(
        "ix_source_versions_user_id_scene_id_created_at",
        "source_versions",
        ["user_id", "scene_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("novel_id", sa.Uuid(), nullable=True),
        sa.Column("analysis", sa.String(length=100), nullable=False),
        sa.Column("prompt_key", sa.String(length=100), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("schema_version", sa.String(length=64), nullable=True),
        sa.Column("provider_kind", sa.String(length=40), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=True),
        sa.Column("model_revision", sa.String(length=200), nullable=True),
        sa.Column("model_config", sa.JSON(), nullable=True),
        sa.Column("model_config_hash", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_analysis_runs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["novel_id"],
            ["novels.id"],
            name=op.f("fk_analysis_runs_novel_id_novels"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analysis_runs")),
        sa.UniqueConstraint("job_id", name=op.f("uq_analysis_runs_job_id")),
    )
    # The base's single-column owner index: analysis_runs keeps it (no
    # composite leads with user_id on this table).
    op.create_index(op.f("ix_analysis_runs_user_id"), "analysis_runs", ["user_id"], unique=False)
    op.create_table(
        "run_sources",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_run_sources_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_run_sources_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_version_id"],
            ["source_versions.id"],
            name=op.f("fk_run_sources_source_version_id_source_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("run_id", "source_version_id", name=op.f("pk_run_sources")),
    )
    # The base's single-column owner index here as well.
    op.create_index(op.f("ix_run_sources_user_id"), "run_sources", ["user_id"], unique=False)
    # The three nullable columns, all values, no FK (the novel_id pattern).
    op.add_column("llm_calls", sa.Column("job_id", sa.Uuid(), nullable=True))
    op.add_column("llm_calls", sa.Column("run_id", sa.Uuid(), nullable=True))
    op.add_column("consistency_findings", sa.Column("run_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    ADR-103:197-199 / ``CONTRIBUTING.md:162-163`` — the history never runs
    destructive DDL downward; restore the dump ``prepare_database`` took before
    the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
