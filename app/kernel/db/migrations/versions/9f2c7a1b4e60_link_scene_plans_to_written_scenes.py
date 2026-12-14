"""link scene plans to written scenes

Revision ID: 9f2c7a1b4e60
Revises: eaf568b9ffc7
Create Date: 2026-12-11 21:03:35.473440

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

# The frozen backfill, inlined: a migration may not import application code
# (the direction is kernel -> capability), and a revision must keep running
# even when that code moves on. The tested statement lives at
# app/capabilities/planning/backfill.py; a drift-guard test asserts the two
# texts stay equal. Do not edit this SQL after shipping.
BACKFILL_SCENE_LINKS_SQL = """
    UPDATE scene_plans AS plan
    SET scene_id = match.scene_id, link_source = 'backfill'
    FROM (
        SELECT candidate.plan_id, candidate.scene_id
        FROM (
            SELECT p.id AS plan_id, s.id AS scene_id,
                   count(*) OVER (PARTITION BY p.id) AS plan_matches,
                   count(*) OVER (PARTITION BY s.id) AS scene_matches
            FROM scene_plans AS p
            JOIN scenes AS s
              ON s.chapter_id = p.chapter_id
             AND s.position = p.position
             AND s.user_id = p.user_id
             AND btrim(s.title) = btrim(p.title)
             AND btrim(p.title) <> ''
            WHERE p.scene_id IS NULL
        ) AS candidate
        WHERE candidate.plan_matches = 1 AND candidate.scene_matches = 1
    ) AS match
    WHERE plan.id = match.plan_id
    """

revision: str = "9f2c7a1b4e60"
down_revision: str | Sequence[str] | None = "eaf568b9ffc7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The link is optional: an unlinked plan is the writer's plan alone. The
    # FK unlinks on the scene's delete (SET NULL) rather than taking the plan
    # down. The one-time backfill pairs old plans with scenes written beside
    # them; it runs before the partial unique index below is in place, so its
    # one-to-one rule is what guarantees the index can be created.
    op.add_column("scene_plans", sa.Column("scene_id", sa.Uuid(), nullable=True))
    op.add_column(
        "scene_plans",
        sa.Column(
            "link_source",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'user'"),
        ),
    )
    op.create_foreign_key(
        op.f("fk_scene_plans_scene_id_scenes"),
        "scene_plans",
        "scenes",
        ["scene_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(sa.text(BACKFILL_SCENE_LINKS_SQL))
    # The temporary 'user' default only let the NOT NULL column be added to
    # existing rows; the backfill sets 'backfill' explicitly via its UPDATE,
    # and later writes state the source themselves.
    op.alter_column("scene_plans", "link_source", server_default=None)
    # One live plan per scene, while any number of plans stay unlinked.
    op.create_index(
        "uq_scene_plans_scene_id",
        "scene_plans",
        ["scene_id"],
        unique=True,
        postgresql_where=sa.text("scene_id IS NOT NULL"),
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    Design D6 / ADR-103 — the history never runs destructive DDL downward;
    restore the dump ``prepare_database`` took before the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
