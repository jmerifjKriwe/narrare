"""add prompt revisions

The text-level half of prompt history (issue #1416, design
2026-12-15-prompt-override-revision-history): one append-only table beside
the override rows, additive only, plus a backfill.

- ``prompt_revisions`` — one immutable revision per effective save of a
  prompt override: full content, the SHA-256 of that text alone, the
  scope (user, prompt key, novel tier or NULL for global), its source
  (save / restore / backfill) and, for a restore, the revision it came
  from. Keyed by scope values, never by a foreign key to
  ``prompt_templates``, so resetting an override cannot cascade the
  history away with it.

Backfill: every live override becomes one ``backfill`` revision stamped
with its row's ``updated_at``, so the text current at upgrade time is not
lost on the first save afterwards.

The models carry the same change in the same commit
(``app/kernel/prompts/models.py``), so the models-vs-history gate stays
equal. ADR-103: the history never runs destructive DDL downward, and
this revision is additive in one direction only.

Revision ID: 77416c1dce70
Revises: b9108c98649d
Create Date: 2026-12-15

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "77416c1dce70"
down_revision: str | Sequence[str] | None = "b9108c98649d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "prompt_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("novel_id", sa.Uuid(), nullable=True),
        sa.Column("prompt_key", sa.String(length=80), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("restored_from", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_prompt_revisions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["novel_id"],
            ["novels.id"],
            name=op.f("fk_prompt_revisions_novel_id_novels"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["restored_from"],
            ["prompt_revisions.id"],
            name=op.f("fk_prompt_revisions_restored_from_prompt_revisions"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prompt_revisions")),
    )
    op.create_index(
        op.f("ix_prompt_revisions_user_id"), "prompt_revisions", ["user_id"], unique=False
    )
    op.create_index(
        op.f("ix_prompt_revisions_user_id_prompt_key_novel_id_created_at"),
        "prompt_revisions",
        ["user_id", "prompt_key", "novel_id", "created_at"],
        unique=False,
    )
    # One backfill revision per live override, stamped with the row's own
    # updated_at; the hash is the text's UTF-8 SHA-256, the same value
    # content_hash() computes in Python.
    op.execute(
        """
        INSERT INTO prompt_revisions
            (id, user_id, novel_id, prompt_key, content, content_hash,
             source, restored_from, created_at)
        SELECT gen_random_uuid(), user_id, novel_id, prompt_key, content,
               encode(sha256(convert_to(content, 'UTF8')), 'hex'),
               'backfill', NULL, updated_at
        FROM prompt_templates
        """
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
