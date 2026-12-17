"""prompt revisions learn the series scope

Contract 2.6 gave the prompt overrides a third tier — the series — after
this history's table was written against two. A revision must live in
its override's own scope: filed under the global tier, a series save
would restore as a global override over every book of the user. So the
revision table takes the series tier in the override table's own shape:
the nullable ``series_id`` (CASCADE from the series), the at-most-one-
scope check, and an index beside the novel's.

The baseline backfill moves here from the table step (77416c1dce70). In
the merged history the two steps can run in either order, and the table
step's backfill knew one scope only: a series override it met would have
become a global revision. This revision runs after both, where the
series tier certainly exists, and asks for every override that holds no
baseline of its own scope yet — right in every order, and never a
second baseline for one override.

The model carries the same change in the same commit
(``app/kernel/prompts/models.py``), so the models-vs-history gate stays
equal. Additive in one direction only (ADR-103).

Revision ID: dd4b8de714ac
Revises: ff57b3d53f67
Create Date: 2026-12-16 21:16:16.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "dd4b8de714ac"
down_revision: str | Sequence[str] | None = "ff57b3d53f67"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("prompt_revisions", sa.Column("series_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_prompt_revisions_series_id_series"),
        "prompt_revisions",
        "series",
        ["series_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_prompt_revisions_series_id"), "prompt_revisions", ["series_id"], unique=False
    )
    op.create_index(
        op.f("ix_prompt_revisions_novel_id"), "prompt_revisions", ["novel_id"], unique=False
    )
    # At most one scope per revision, decided by the database — the
    # override table's own check, the convention's own rendered name.
    op.create_check_constraint(
        op.f("ck_prompt_revisions_at_most_one_scope"),
        "prompt_revisions",
        "novel_id IS NULL OR series_id IS NULL",
    )
    # One baseline per override, in its own scope, only where none stands.
    op.execute(
        """
        INSERT INTO prompt_revisions
            (id, user_id, novel_id, series_id, prompt_key, content, content_hash,
             source, restored_from, created_at)
        SELECT gen_random_uuid(), t.user_id, t.novel_id, t.series_id, t.prompt_key,
               t.content, encode(sha256(convert_to(t.content, 'UTF8')), 'hex'),
               'backfill', NULL, t.updated_at
        FROM prompt_templates t
        WHERE NOT EXISTS (
            SELECT 1 FROM prompt_revisions r
            WHERE r.source = 'backfill'
              AND r.user_id = t.user_id
              AND r.prompt_key = t.prompt_key
              AND r.novel_id IS NOT DISTINCT FROM t.novel_id
              AND r.series_id IS NOT DISTINCT FROM t.series_id
        )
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
