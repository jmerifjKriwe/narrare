"""add proposals and proposal_hunks

The stored AI-change contract (design sections 6/7, roadmap 2.2): two new
tables, additive only, no data move.

- ``proposals`` — one generation over one passage of one scene: the running
  compare-and-swap stamp (``body_version``), the stored ``base_passage`` its
  hunks offset into and where that passage started in the scene
  (``base_start``), the writer's instruction and the run metadata copied
  onto the row (prompt/schema versions, model-config hash). ``job_id``,
  ``run_id`` and ``source_version_id`` are UUID values without a foreign
  key — the uniform-run (2.1) and scene-version (2.4) seams.
- ``proposal_hunks`` — one changed paragraph region per row: passage-relative
  ``base_start``/``base_end``, the canonical ``replacement`` stored opaque,
  the ``EvidenceSpan``-style quote/prefix/suffix anchor, and the per-hunk
  decision (``status``/``decided_at``), unique per proposal by ordinal.

Both ends cascade (novel, scene, proposal, user). The models carry the same
change in the same commit (``app/capabilities/writing/models.py``), so the
models-vs-history gate stays equal. ADR-103: the history never runs
destructive DDL downward, and this revision is additive in one direction.

Revision ID: da3135e7550b
Revises: bed4cdecd2b1
Create Date: 2026-12-15 10:30:18.581293

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "da3135e7550b"
down_revision: str | Sequence[str] | None = "bed4cdecd2b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("novel_id", sa.Uuid(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("body_version", sa.String(length=64), nullable=False),
        sa.Column("base_passage", sa.Text(), nullable=False),
        sa.Column("base_start", sa.Integer(), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("schema_version", sa.String(length=64), nullable=True),
        sa.Column("model_config_hash", sa.String(length=64), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("source_version_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["novel_id"],
            ["novels.id"],
            name=op.f("fk_proposals_novel_id_novels"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["scene_id"],
            ["scenes.id"],
            name=op.f("fk_proposals_scene_id_scenes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_proposals_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposals")),
    )
    op.create_index(op.f("ix_proposals_novel_id"), "proposals", ["novel_id"], unique=False)
    op.create_index(op.f("ix_proposals_scene_id"), "proposals", ["scene_id"], unique=False)
    op.create_index(op.f("ix_proposals_user_id"), "proposals", ["user_id"], unique=False)
    op.create_table(
        "proposal_hunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("base_start", sa.Integer(), nullable=False),
        sa.Column("base_end", sa.Integer(), nullable=False),
        sa.Column("replacement", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("prefix", sa.String(length=64), nullable=False),
        sa.Column("suffix", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["proposals.id"],
            name=op.f("fk_proposal_hunks_proposal_id_proposals"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_proposal_hunks_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposal_hunks")),
        sa.UniqueConstraint(
            "proposal_id", "ordinal", name=op.f("uq_proposal_hunks_proposal_id_ordinal")
        ),
    )
    op.create_index(
        op.f("ix_proposal_hunks_proposal_id"), "proposal_hunks", ["proposal_id"], unique=False
    )
    op.create_index(op.f("ix_proposal_hunks_user_id"), "proposal_hunks", ["user_id"], unique=False)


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
