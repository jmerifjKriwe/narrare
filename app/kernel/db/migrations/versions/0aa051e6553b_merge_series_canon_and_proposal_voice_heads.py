"""merge the series-canon and proposal/voice heads

This branch and main each grew a migration chain: the branch added the
Contract 2.6 canon chain — entities supporting series canon and overlays
(`0fdc2c2a5156`), series lifecycle and volume order (`801cee179ec9`),
and the series prompt tier with voice inheritance (`1223d8e4af11`) —
while main's 2.2/2.3 work had already spliced its proposal,
voice-profile, versions/comments and uniform-run chains into
`6ca3630e3ead`. A merge that carries both sides carries both chains,
and alembic refuses two heads — this revision is the empty splice that
makes one history of them. Nothing runs here: the branches touched
different columns of the same tables through compatible operations, and
the next revision continues from one head again.

Revision ID: 0aa051e6553b
Revises: 6ca3630e3ead, 1223d8e4af11
Create Date: 2026-12-16 10:05:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "0aa051e6553b"
down_revision: str | Sequence[str] | None = ("6ca3630e3ead", "1223d8e4af11")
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
