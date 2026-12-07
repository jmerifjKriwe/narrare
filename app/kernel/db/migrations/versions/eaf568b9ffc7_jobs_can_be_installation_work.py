"""jobs can be installation work

Revision ID: eaf568b9ffc7
Revises: 1f640cce8c67
Create Date: 2026-12-07 21:27:47.630943

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

from app.kernel.jobs.models import DOWNLOAD_KIND

revision: str = "eaf568b9ffc7"
down_revision: str | Sequence[str] | None = "1f640cce8c67"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The wizard's download runs before any user exists (spec §5.6, build
    # fact 2026-12-07): the owner becomes optional, and the database's own
    # CHECK fences the exception — a row without an owner is a download
    # row, never anything else. The kind rides the kernel constant, so the
    # DDL and the handler read one string.
    op.alter_column("jobs", "user_id", existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint(
        # op.f: the name is the convention's own rendering already — the
        # models declare ``ownerless_is_download`` and the convention
        # prefixes it, so this DDL must not gain a second prefix.
        op.f("ck_jobs_ownerless_is_download"),
        "jobs",
        f"user_id IS NOT NULL OR kind = '{DOWNLOAD_KIND}'",
    )


def downgrade() -> None:
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump "
        "(ADR-103:197-199; CONTRIBUTING.md:162-163)"
    )
