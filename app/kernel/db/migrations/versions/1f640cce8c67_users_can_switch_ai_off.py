"""users can switch AI off

The switch half of the honest states (PR 3, spec §5.2 as amended
2026-12-07): one additive column, no data move.

- ``users.ai_disabled`` — the user's own answer to "should AI write
  here?". When it stands, both resolvers (``resolve_provider`` and
  ``resolve_embedding_provider``) answer the frozen ``AiDisabled`` sentinel
  before any tier is consulted, and the AI surfaces refuse with the coded
  409 ``ai-disabled`` — the streaming face as the same code's SSE error
  frame. ``server_default="false"`` keeps an installation that predates the
  column exactly where it was: AI on.

The models carry the same change in the same commit
(``app/kernel/contracts/user.py``), so the models-vs-history gate stays
equal. ADR-103:197-199: the history never runs destructive DDL downward,
and this revision is additive in one direction only.

Revision ID: 1f640cce8c67
Revises: 016e692f6b3d
Create Date: 2026-12-07 15:17:59.157992

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "1f640cce8c67"
down_revision: str | Sequence[str] | None = "016e692f6b3d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("ai_disabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    ADR-103:197-199 / ``CONTRIBUTING.md:162-163`` — the history never runs
    destructive DDL downward; restore the dump ``prepare_database`` took before
    the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
