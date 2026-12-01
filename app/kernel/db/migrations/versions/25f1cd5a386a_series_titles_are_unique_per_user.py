"""series titles are unique per user, case-insensitively

The settings select resolves a book's series link by title, so one atelier
holds one series per name (#902). The service has refused a duplicate since
the series door shipped, but its check-then-insert left a window: two
concurrent creates of one name could both pass and land two rows, and the
select then showed an indistinguishable pair. A unique expression index on
``(user_id, lower(title))`` closes the window at the database — the
default-profile race's shape (#896).

The case-insensitive form matches what a reader means by "the same name":
two rows that differ only by case are one series to the select that joins on
the stored title, so the index refuses them together. A database that
already holds such a pair fails this index creation with Postgres's own
named error; repairing the rows is a judgment call this history does not
make for its operator.

The new index opens with ``user_id``, so the table's inherited
``ix_series_user_id`` answers no read it does not; it goes in the same
revision, the way ``ix_llm_calls_user_id`` did (#749), and the models drop
the inherited ``index=True`` so both schema paths agree.

Revision ID: 25f1cd5a386a
Revises: 0864fc68e8b5
Create Date: 2026-12-01 09:35:57.208476

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "25f1cd5a386a"
down_revision: str | Sequence[str] | None = "0864fc68e8b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_series_user_id_lower_title",
        "series",
        ["user_id", sa.text("lower(title)")],
        unique=True,
    )
    # The unique index opens with user_id, so the single-column index the
    # table shipped with (5f0abb086f07) answers no read it does not and only
    # costs its write (issue #749's shape). The models drop the inherited
    # index in the same change, so neither schema path declares it.
    op.drop_index(op.f("ix_series_user_id"), table_name="series")


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    Design D6 / ADR-103 — the history never runs destructive DDL downward;
    restore the dump ``prepare_database`` took before the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
