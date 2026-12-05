"""add evidence spans

The span half of the evidence foundation (PR 2 of the wave, evidence design
§6.2, §6.5): two new tables, additive only, no data move.

- ``evidence_spans`` — a finding's quote anchored where it resolved: the
  cited half (``source_version_id``, ``start_n``, ``end_n``) names the
  version and the N-coordinate offsets it first resolved at and never
  moves; the checked half (``resolution``, ``checked_start_n``,
  ``checked_end_n``) is the re-check's verdict, refreshed on every new read
  of the scene. ``source_version_id`` cascades from its version.
- ``finding_evidence`` — the link: which spans a finding rests on, the pair
  its primary key.

No check constraint: the invariants are the resolver's (a blank quote is
refused before any search; the fold is the formatting reader's whitespace
class and nothing else), not the database's — design §6.2.

The models carry the same change in the same commit
(``app/capabilities/knowledge/models.py``), so the models-vs-history gate
stays equal. ADR-103:197-199: the history never runs destructive DDL
downward, and this revision is additive in one direction only.

Revision ID: a2a1bab7a298
Revises: 9d3b71c4ae52
Create Date: 2026-12-04 09:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "a2a1bab7a298"
down_revision: str | Sequence[str] | None = "9d3b71c4ae52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evidence_spans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("prefix", sa.String(length=64), nullable=False),
        sa.Column("suffix", sa.String(length=64), nullable=False),
        sa.Column("start_n", sa.Integer(), nullable=False),
        sa.Column("end_n", sa.Integer(), nullable=False),
        sa.Column("resolution", sa.String(length=16), nullable=False),
        sa.Column("checked_start_n", sa.Integer(), nullable=True),
        sa.Column("checked_end_n", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_evidence_spans_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_version_id"],
            ["source_versions.id"],
            name=op.f("fk_evidence_spans_source_version_id_source_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_spans")),
    )
    op.create_index(op.f("ix_evidence_spans_user_id"), "evidence_spans", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_evidence_spans_source_version_id"),
        "evidence_spans",
        ["source_version_id"],
        unique=False,
    )
    op.create_table(
        "finding_evidence",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("span_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_finding_evidence_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["consistency_findings.id"],
            name=op.f("fk_finding_evidence_finding_id_consistency_findings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["span_id"],
            ["evidence_spans.id"],
            name=op.f("fk_finding_evidence_span_id_evidence_spans"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("finding_id", "span_id", name=op.f("pk_finding_evidence")),
    )
    # The base's single-column owner index here as well.
    op.create_index(
        op.f("ix_finding_evidence_user_id"), "finding_evidence", ["user_id"], unique=False
    )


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
