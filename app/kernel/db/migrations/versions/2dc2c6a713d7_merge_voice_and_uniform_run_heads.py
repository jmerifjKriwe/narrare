"""merge the voice-profiles and uniform-run heads

This branch and main each grew a migration from ``bed4cdecd2b1`` (the
scene-passages/scene-link splice): the branch added ``voice_profiles``
(``7a966674229c``) while main added the run read indexes
(``b9108c98649d``, PR #1427's uniform run). A merge that carries both
sides carries both chains, and alembic refuses two heads — this
revision is the empty splice that makes one history of them. Nothing
runs here: the branches touched different tables, and the next
revision continues from one head again.

Revision ID: 2dc2c6a713d7
Revises: 7a966674229c, b9108c98649d
Create Date: 2026-12-15 13:40:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "2dc2c6a713d7"
down_revision: str | Sequence[str] | None = ("7a966674229c", "b9108c98649d")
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
