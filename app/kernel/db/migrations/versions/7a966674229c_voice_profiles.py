"""add voice profiles

Contract 2.3 (spec 2026-12-12-voice-profile-design 5.4): one kernel table
for an author subject and a character subject, created additive-only.

- voice_profiles -- the shared linguistic core, the character-only
  psychological block (want/need/lie) and the author-only narrative
  extension on one row shape, with the provenance block (origin,
  prompt key/version, shape_version, evidence ids, analysis run id
  without a foreign key).
- UNIQUE(entity_id) -- one character row per entity.
- Two partial unique indexes scoped to author rows, predicates verbatim,
  plus the subject_kind check. The subject predicate is load-bearing
  (review B1): character rows copy novel_id from their entity, so an
  unscoped author index would forbid the second character profile in a
  novel.

The model lands in the same commit (ADR-103). The downgrade is not a
script: restore the pre-migration dump.

Revision ID: 7a966674229c
Revises: bed4cdecd2b1
Create Date: 2026-12-15

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]
from sqlalchemy.dialects import postgresql

revision: str = "7a966674229c"
down_revision: str | Sequence[str] | None = "bed4cdecd2b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "voice_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subject_kind", sa.String(length=16), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("novel_id", sa.Uuid(), nullable=True),
        sa.Column("diction", sa.Text(), nullable=True),
        sa.Column("syntax_habits", sa.Text(), nullable=True),
        sa.Column("rhythm_cadence", sa.Text(), nullable=True),
        sa.Column("speech_habits", sa.Text(), nullable=True),
        sa.Column("address_forms", sa.Text(), nullable=True),
        sa.Column("catchphrases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("taboo_words", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("example_lines", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("want", sa.Text(), nullable=True),
        sa.Column("need", sa.Text(), nullable=True),
        sa.Column("lie", sa.Text(), nullable=True),
        sa.Column("narrative_person", sa.Text(), nullable=True),
        sa.Column("tense", sa.Text(), nullable=True),
        sa.Column("pov_habits", sa.Text(), nullable=True),
        sa.Column("narrator_distance", sa.Text(), nullable=True),
        sa.Column("origin", sa.String(length=32), nullable=False),
        sa.Column("prompt_key", sa.String(length=80), nullable=True),
        sa.Column("prompt_version", sa.String(length=80), nullable=True),
        sa.Column("shape_version", sa.String(length=64), nullable=False),
        sa.Column("evidence_span_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "subject_kind IN ('author', 'character')",
            name=op.f("ck_voice_profiles_subject_kind"),
        ),
        sa.CheckConstraint(
            "(subject_kind = 'character') = (entity_id IS NOT NULL)",
            name=op.f("ck_voice_profiles_subject_entity_pair"),
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entities.id"],
            name=op.f("fk_voice_profiles_entity_id_entities"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["novel_id"],
            ["novels.id"],
            name=op.f("fk_voice_profiles_novel_id_novels"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_voice_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voice_profiles")),
        sa.UniqueConstraint("entity_id", name="uq_voice_profiles_one_per_entity"),
    )
    op.create_index(
        op.f("ix_voice_profiles_novel_id"), "voice_profiles", ["novel_id"], unique=False
    )
    op.create_index(op.f("ix_voice_profiles_user_id"), "voice_profiles", ["user_id"], unique=False)
    op.create_index(
        "uq_voice_profiles_one_author_per_novel",
        "voice_profiles",
        ["user_id", "novel_id"],
        unique=True,
        postgresql_where=sa.text("subject_kind = 'author' AND novel_id IS NOT NULL"),
    )
    op.create_index(
        "uq_voice_profiles_one_author_default",
        "voice_profiles",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("subject_kind = 'author' AND novel_id IS NULL"),
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    ADR-103:197-199 / CONTRIBUTING.md:162-163 -- the history never runs
    destructive DDL downward; restore the dump prepare_database took before
    the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
