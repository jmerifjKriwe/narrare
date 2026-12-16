"""merge the proposal and versions/comments heads

This branch and main each grew a migration chain from bed4cdecd2b1:
the branch added proposals and proposal_hunks (da3135e7550b, contract
2.2) while main spliced the versions/comments head (894f568d6f1d,
contract 2.4) with the uniform-run head (b9108c98649d, contract 2.1)
into 673054bb2970. A merge that carries both sides carries both
chains, and alembic refuses two heads — this revision is the empty
splice that makes one history of them. Nothing runs here: the branches
touched different tables, and the next revision continues from one
head again.

Revision ID: e748aeacd1cb
Revises: da3135e7550b, 673054bb2970
Create Date: 2026-12-15 20:20:14.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "e748aeacd1cb"
down_revision: str | Sequence[str] | None = ("da3135e7550b", "673054bb2970")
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
