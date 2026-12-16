"""merge the prompt revisions and main heads

The owner merged main into this branch twice (d8527e470, 8d9743ada) to
pick up the proposal, voice-profile, notes and route-loading work; the
merges united the code but not the migration lines: main ends at its
series-canon-and-notes splice (e3d51ac09ac9), this branch's
prompt-revisions line ends at the revision that added ``prompt_revisions``
(77416c1dce70). Two heads are exactly what the merge left — this
revision is the empty splice that makes one history of them.

Nothing runs here: the lines touched different tables, and the next
revision continues from one head again.

Revision ID: ff57b3d53f67
Revises: 77416c1dce70, e3d51ac09ac9
Create Date: 2026-12-16 16:25:25.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "ff57b3d53f67"
down_revision: str | Sequence[str] | None = ("77416c1dce70", "e3d51ac09ac9")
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
