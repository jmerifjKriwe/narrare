"""embedding profiles and document generations

The profile half of the embedding generation (PR 2b, spec §5.4 as amended
2026-12-06): one new table, one additive column — no data move.

- ``embedding_profiles`` — one configured embedding model per user, the
  knowledge base's generation. The partial unique index
  ``uq_embedding_profiles_one_active_per_user`` on ``user_id`` where
  ``is_active`` keeps exactly one active row per user, the same
  exactly-one shape the LLM profiles' default flip uses; the table CHECK
  ``ck_embedding_profiles_last_check_pair`` keeps the last-check stamp's
  two columns null exactly together, so the pair cannot drift.
- ``documents.embedding_profile_id`` — the document's generation: the
  profile that embedded it, NULL for the environment tier's rows. The FK
  is RESTRICT: a profile that still embeds documents is a generation a
  delete would erase, so the delete guard answers with the count and the
  database is the atomic backstop behind it.

The models carry the same change in the same commit
(``app/kernel/embeddings/models.py``, ``app/kernel/contracts/knowledge.py``),
so the models-vs-history gate stays equal. ADR-103:197-199: the history
never runs destructive DDL downward, and this revision is additive in one
direction only.

Revision ID: 016e692f6b3d
Revises: a2a1bab7a298
Create Date: 2026-12-06 14:16:25.365861

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "016e692f6b3d"
down_revision: str | Sequence[str] | None = "a2a1bab7a298"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "embedding_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("base_url", sa.String(length=500), nullable=True),
        sa.Column("api_key", sa.Text(), nullable=False),
        sa.Column("api_key_hint", sa.String(length=8), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("model_revision", sa.String(length=200), nullable=True),
        sa.Column("dimensions", sa.Integer(), nullable=True),
        sa.Column("normalisation", sa.String(length=40), nullable=False),
        sa.Column("prefix_rules", sa.String(length=500), nullable=False),
        sa.Column("language_range", sa.String(length=60), nullable=False),
        sa.Column("configuration_hash", sa.String(length=64), nullable=False),
        sa.Column("license_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("batch_size", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_check_ok", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(last_checked_at IS NULL) = (last_check_ok IS NULL)",
            name=op.f("ck_embedding_profiles_last_check_pair"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_embedding_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embedding_profiles")),
    )
    op.create_index(
        op.f("ix_embedding_profiles_user_id"), "embedding_profiles", ["user_id"], unique=False
    )
    op.create_index(
        "uq_embedding_profiles_one_active_per_user",
        "embedding_profiles",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.add_column("documents", sa.Column("embedding_profile_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_documents_embedding_profile_id"),
        "documents",
        ["embedding_profile_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_documents_embedding_profile_id_embedding_profiles"),
        "documents",
        "embedding_profiles",
        ["embedding_profile_id"],
        ["id"],
        ondelete="RESTRICT",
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
