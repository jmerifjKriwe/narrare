"""merge the voice and versions/comments heads

Two splices each united a bed4cdecd2b1 child with the uniform-run
indexes (b9108c98649d): this branch's 2dc2c6a713d7 (voice
profiles 7a966674229c + run indexes) and main's 673054bb2970
(scene comments 894f568d6f1d + run indexes, PR #1435). The owner
update merged the branches but not the splices, leaving two heads --
this revision is the empty splice that makes one history of them.
Nothing runs here: the branches touched different tables, and the
next revision continues from one head again.

Revision ID: 2880c2e5fd0e
Revises: 2dc2c6a713d7, 673054bb2970
Create Date: 2026-12-15 17:00:03.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "2880c2e5fd0e"
down_revision: str | Sequence[str] | None = ("2dc2c6a713d7", "673054bb2970")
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
