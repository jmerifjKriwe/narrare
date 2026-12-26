"""scene version rescue metadata

Revision ID: a3f7c2d19e64
Revises: b7e4c1a9f203
Create Date: 2026-12-25 04:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "a3f7c2d19e64"
down_revision: str | Sequence[str] | None = "b7e4c1a9f203"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("scene_versions", sa.Column("import_id", sa.Uuid(), nullable=True))
    op.add_column(
        "scene_versions",
        sa.Column("source_title", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "scene_versions",
        sa.Column("source_chapter_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "scene_versions",
        sa.Column("source_chapter_title", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "scene_versions",
        sa.Column("source_position", sa.Integer(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_scene_versions_import_scene",
        "scene_versions",
        ["user_id", "novel_id", "import_id", "scene_id"],
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    ADR-103:197-199 / ``CONTRIBUTING.md:162-163`` -- the history never runs
    destructive DDL downward; restore the dump ``prepare_database`` took before
    the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
