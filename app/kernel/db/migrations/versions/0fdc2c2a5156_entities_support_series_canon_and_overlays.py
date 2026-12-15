"""entities support series canon and overlays

Contract 2.6 Task 2: the shared ``entities`` table learns two-tier
ownership. ``novel_id`` becomes nullable and ``series_id`` joins it as
the XOR alternative (Decision 1 = B) — ``ck_entities_exact_owner`` is
the database's word that exactly one owner stands. ``series_id`` is
``ON DELETE RESTRICT`` (Decision 3 = A): a series that still owns canon
cannot be deleted raw, so no caller can take shared canon silently.
``overrides_entity_id`` marks a volume overlay of one canon row: only
on novel rows (``ck_entities_override_is_novel_scoped``), never itself
(``ck_entities_no_self_override``), at most one per canon per novel
(``uq_entities_one_override_per_novel_canon``), and SET NULL when the
canon row goes — the overlay keeps its content as a standalone volume
entity.

Every legacy row already stands novel-owned with both new columns
NULL, which passes every new rule untouched: the upgrade carries real
canon over real rows without rewriting any of it. The CHECK names are
the naming convention's rendering of the models' suffixes, exactly as
the jobs check precedent does it.

Hand-written (2026-12-15): ``just db-revision`` refuses here with
"Target database is not up to date" — the development database stands
behind this history's head, the same refusal Task 1 met. The replay
gate (``test_entities_series_canon_constraints_and_no_downgrade`` plus
the models diff) verifies this file against the models.

Revision ID: 0fdc2c2a5156
Revises: 801cee179ec9
Create Date: 2026-12-15 00:00:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "0fdc2c2a5156"
down_revision: str | Sequence[str] | None = "801cee179ec9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The novel owner becomes optional: series canon has no novel.
    op.alter_column("entities", "novel_id", existing_type=sa.Uuid(), nullable=True)
    op.create_index("ix_entities_novel_id", "entities", ["novel_id"], unique=False)
    # The series owner: RESTRICT, so shared canon can never fall with a
    # raw series delete — the service's explicit demote/delete choice is
    # the only way through (Decision 3 = A).
    op.add_column("entities", sa.Column("series_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_entities_series_id_series"),
        "entities",
        "series",
        ["series_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_entities_series_id", "entities", ["series_id"], unique=False)
    # The volume overlay link: SET NULL, so deleting the canon row by
    # the explicit choice leaves the overlay's own content standing as
    # a standalone volume entity.
    op.add_column("entities", sa.Column("overrides_entity_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_entities_overrides_entity_id_entities"),
        "entities",
        "entities",
        ["overrides_entity_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_entities_overrides_entity_id", "entities", ["overrides_entity_id"], unique=False
    )
    # The ownership rules, decided by the database. op.f: each name is
    # the convention's own rendering already — the models declare the
    # suffixes and the convention prefixes them, so this DDL must not
    # gain a second prefix (the jobs-check precedent).
    op.create_check_constraint(
        op.f("ck_entities_exact_owner"),
        "entities",
        "(novel_id IS NOT NULL AND series_id IS NULL)"
        " OR (novel_id IS NULL AND series_id IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_entities_override_is_novel_scoped"),
        "entities",
        "overrides_entity_id IS NULL OR novel_id IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_entities_no_self_override"),
        "entities",
        "overrides_entity_id IS NULL OR overrides_entity_id <> id",
    )
    # One overlay per canon per novel, decided by the database: the
    # plain CHECKs cannot see a second overlay row.
    op.create_index(
        "uq_entities_one_override_per_novel_canon",
        "entities",
        ["novel_id", "overrides_entity_id"],
        unique=True,
        postgresql_where=sa.text("novel_id IS NOT NULL AND overrides_entity_id IS NOT NULL"),
    )


def downgrade() -> None:
    """Downgrade is not a script: the pre-migration dump is the way back.

    Design D6 / ADR-103 — the history never runs destructive DDL downward;
    restore the dump ``prepare_database`` took before the upgrade instead.
    """
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
