"""series lifecycle and volume order

Contract 2.6 Task 1: a series gains its ``description`` and ``updated_at``
(backfilled from ``created_at``), and a volume number is unique inside its
series. The partial unique index ``uq_novels_series_volume`` (Decision
4 = A) refuses a second "Band 1" in one series while gaps (1 and 3) and
unnumbered spin-offs (NULL ``series_volume``) stand; standalone books stay
outside the index entirely.

Legacy rows may already carry duplicates — two books both numbered 1 in
one series. Before the index lands, the later ``created_at`` of each
duplicate group loses its number (NULL); the earliest keeps it, so the
number stays with the book that claimed it first and the index creation
never fails on an existing shelf. The unnumbered book is ordered after
the numbered volumes, exactly like a spin-off.

Revision ID: 801cee179ec9
Revises: bed4cdecd2b1
Create Date: 2026-12-15 00:00:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "801cee179ec9"
down_revision: str | Sequence[str] | None = "bed4cdecd2b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("series", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("series", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    # The backfill: a series that existed before this step was last written
    # when it was created, so its stamp starts there — never invented.
    op.execute("UPDATE series SET updated_at = created_at")
    op.alter_column("series", "updated_at", nullable=False)
    # Deduplicate legacy volume numbers: within one (series, volume) group
    # the earliest created_at keeps the number; later duplicates lose it.
    op.execute(
        "UPDATE novels SET series_volume = NULL WHERE id IN ("
        "SELECT id FROM ("
        "SELECT id, ROW_NUMBER() OVER ("
        "PARTITION BY series_id, series_volume "
        "ORDER BY created_at ASC, id ASC"
        ") AS rn FROM novels "
        "WHERE series_id IS NOT NULL AND series_volume IS NOT NULL"
        ") ranked WHERE rn > 1)"
    )
    op.create_index(
        "uq_novels_series_volume",
        "novels",
        ["series_id", "series_volume"],
        unique=True,
        postgresql_where=sa.text("series_id IS NOT NULL AND series_volume IS NOT NULL"),
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    Design D6 / ADR-103 — the history never runs destructive DDL downward;
    restore the dump ``prepare_database`` took before the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
