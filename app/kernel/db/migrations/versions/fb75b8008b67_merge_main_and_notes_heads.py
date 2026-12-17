"""merge the main and notes heads

The owner merged main into this branch (28730b27f) to pick up the
proposal and voice-profile work; the merge united the code but not
the migration lines: main ends at its proposal/voice splice
(6ca3630e3ead), this branch's notes line ends at the notes scratchpad
revision (e0d5e7c6a9e3). Two heads are exactly what the merge left —
this revision is the empty splice that makes one history of them.
Nothing runs here: the lines touched different tables, and the next
revision continues from one head again.

Revision ID: fb75b8008b67
Revises: 6ca3630e3ead, e0d5e7c6a9e3
Create Date: 2026-12-16 09:37:40.295540

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "fb75b8008b67"
down_revision: str | Sequence[str] | None = ("6ca3630e3ead", "e0d5e7c6a9e3")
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
