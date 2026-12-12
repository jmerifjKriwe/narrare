"""merge the scene-passages and scene-link heads

This branch and main each grew a migration from ``eaf568b9ffc7`` (jobs can
be installation work): the branch added ``scene_passages``
(``85e7c943bc2e``) while main linked scene plans to written scenes
(``9f2c7a1b4e60``). A merge that carries both sides carries both chains,
and alembic refuses two heads — this revision is the empty splice that
makes one history of them. Nothing runs here: the branches touched
different tables, and the next revision continues from one head again.

Revision ID: bed4cdecd2b1
Revises: 85e7c943bc2e, 9f2c7a1b4e60
Create Date: 2026-12-12 13:10:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "bed4cdecd2b1"
down_revision: str | Sequence[str] | None = ("85e7c943bc2e", "9f2c7a1b4e60")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    """A merge has no downward script; the pre-migration dump is the way back.

    The splice ran nothing upward, so there is nothing to undo; refusing
    loud keeps the merge from reading as a revision whose downgrade
    silently works.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
