"""add notes scratchpad

Revision ID: e0d5e7c6a9e3
Revises: 673054bb2970
Create Date: 2026-12-16

The notes table (2.7): one user-owned thought per row, outside every
novel — optional title, contract type with its CHECK, Markdown body as
text, normalized tags as JSONB with the GIN index the containment filter
reads. Hand-checked against the model (the dev database carries drift an
autogenerate would copy into the revision).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e0d5e7c6a9e3"
down_revision: str | Sequence[str] | None = "673054bb2970"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("note_type", sa.String(length=16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note_type IN ('idea', 'concept', 'question', 'other')",
            name="ck_notes_note_type",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notes")),
    )
    op.create_index("ix_notes_tags_gin", "notes", ["tags"], unique=False, postgresql_using="gin")
    op.create_index("ix_notes_user_id", "notes", ["user_id"], unique=False)


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    ADR-103:197-199 / CONTRIBUTING.md:162-163 — the history never runs
    destructive DDL downward; restore the dump ``prepare_database`` took
    before the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
