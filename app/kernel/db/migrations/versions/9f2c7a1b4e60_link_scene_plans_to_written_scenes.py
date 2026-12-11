"""link scene plans to written scenes

Revision ID: 9f2c7a1b4e60
Revises: eaf568b9ffc7
Create Date: 2026-12-11 21:03:35.473440

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

from app.capabilities.planning.backfill import BACKFILL_SCENE_LINKS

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
    op.execute(BACKFILL_SCENE_LINKS)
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
