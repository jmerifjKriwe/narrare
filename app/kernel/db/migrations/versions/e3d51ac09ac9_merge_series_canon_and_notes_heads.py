"""merge the series-canon and notes heads

The 2.6 series update merged main (394838bd9) to pick up the notes
scratchpad work; the merge united the code but not the migration
lines: this branch ends at its series-canon splice (0aa051e6553b,
which joined the series line 1223d8e4af11 with main's proposal/voice
splice 6ca3630e3ead), main ends at its notes splice (fb75b8008b67,
which joined the same 6ca3630e3ead with the notes scratchpad revision
e0d5e7c6a9e3). Two heads are exactly what the merge left — this
revision is the empty splice that makes one history of them.
Nothing runs here: the lines touched different tables, and the next
revision continues from one head again.

Revision ID: e3d51ac09ac9
Revises: 0aa051e6553b, fb75b8008b67
Create Date: 2026-12-16 15:21:46

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "e3d51ac09ac9"
down_revision: str | Sequence[str] | None = ("0aa051e6553b", "fb75b8008b67")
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
