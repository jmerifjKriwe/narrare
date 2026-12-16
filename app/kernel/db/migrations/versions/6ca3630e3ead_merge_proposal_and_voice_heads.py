"""merge the proposal and voice-profile heads

This branch spliced its proposal head (da3135e7550b) with main's
versions/comments and uniform-run splice (673054bb2970) into
e748aeacd1cb; main's 2.3 line spliced its voice head with the same
673054bb2970 into 2880c2e5fd0e. The owner update merged the branches
but not the splices, leaving two heads — this revision is the empty
splice that makes one history of them. Nothing runs here: the
branches touched different tables, and the next revision continues
from one head again.

Revision ID: 6ca3630e3ead
Revises: e748aeacd1cb, 2880c2e5fd0e
Create Date: 2026-12-16 06:15:28.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "6ca3630e3ead"
down_revision: str | Sequence[str] | None = ("e748aeacd1cb", "2880c2e5fd0e")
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
