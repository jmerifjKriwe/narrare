"""Schema catalog diffing, split out of migrate.py: comparing a live
database catalog against the models' metadata (the equality gate).
"""

import logging
from typing import TYPE_CHECKING, Any

from alembic.autogenerate import compare_metadata
from alembic.config import Config  # noqa: TC002
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, MetaData, UniqueConstraint, text

from app.kernel.db.base import Base
from app.kernel.db.revisions import register_models

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection


logger = logging.getLogger(__name__)


_FK_ACTIONS = {
    "a": "NO ACTION",
    "r": "RESTRICT",
    "c": "CASCADE",
    "n": "SET NULL",
    "d": "SET DEFAULT",
}


_FK_MATCH = {"f": "FULL", "p": "PARTIAL", "s": "SIMPLE"}


def _catalog_fk_action(code: str | None) -> str:
    return _FK_ACTIONS.get((code or "a").lower(), (code or "a").upper())


def _catalog_fk_match(code: str | None) -> str:
    return _FK_MATCH.get((code or "s").lower(), (code or "s").upper())


def _model_fk_action(value: str | None) -> str:
    if value is None:
        return "NO ACTION"
    return value.upper()


def _model_fk_match(value: str | None) -> str:
    if value is None:
        return "SIMPLE"
    return value.upper()


def _pg_constraint_rows(connection: Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        text(
            """
            SELECT
              n.nspname AS schema_name,
              cl.relname AS table_name,
              c.conname AS constraint_name,
              c.contype::text AS kind,
              c.condeferrable AS deferrable,
              c.condeferred AS initially_deferred,
              c.confdeltype::text AS fk_ondelete,
              c.confupdtype::text AS fk_onupdate,
              c.confmatchtype::text AS fk_match,
              ref.relname AS referred_table,
              pg_get_constraintdef(c.oid, true) AS definition,
              (
                SELECT array_agg(a.attname ORDER BY k.ord)
                FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord)
                JOIN pg_attribute AS a
                  ON a.attrelid = c.conrelid AND a.attnum = k.attnum
              ) AS columns,
              (
                SELECT array_agg(a.attname ORDER BY k.ord)
                FROM unnest(c.confkey) WITH ORDINALITY AS k(attnum, ord)
                JOIN pg_attribute AS a
                  ON a.attrelid = c.confrelid AND a.attnum = k.attnum
              ) AS referred_columns
            FROM pg_constraint AS c
            JOIN pg_class AS cl ON cl.oid = c.conrelid
            JOIN pg_namespace AS n ON n.oid = cl.relnamespace
            LEFT JOIN pg_class AS ref ON ref.oid = c.confrelid
            WHERE n.nspname = 'public'
              AND c.contype IN ('p', 'f', 'u', 'c')
            """
        )
    ).mappings()
    return [dict(row) for row in rows]


def catalog_diffs(metadata: MetaData, connection: Connection) -> list[tuple[object, ...]]:
    """Schema drifts compare_metadata cannot see, read from Postgres catalogs.

    The returned tuples are describable by ``_describe()`` and must not look
    like Alembic unique-constraint rename pairs (``add_constraint``/
    ``remove_constraint`` with ``UniqueConstraint`` objects), because the
    bootstrap normalization consumes those.
    """
    table_names = {table.name for table in metadata.sorted_tables}
    existing_tables = {
        row[0]
        for row in connection.execute(
            text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public' AND tablename = ANY(:names)"
            ),
            {"names": list(table_names)},
        ).all()
    }
    rows = _pg_constraint_rows(connection)
    actual_by_table_kind: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row["table_name"] not in table_names:
            continue
        actual_by_table_kind.setdefault((row["table_name"], row["kind"]), []).append(row)

    diffs: list[tuple[object, ...]] = []
    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            continue

        # Primary key: columns and order.
        expected_pk = [column.name for column in table.primary_key.columns]
        actual_pks = actual_by_table_kind.get((table.name, "p"), [])
        actual_pk = list(actual_pks[0]["columns"] or []) if actual_pks else []
        actual_pk_name = actual_pks[0]["constraint_name"] if actual_pks else None
        if expected_pk != actual_pk:
            diffs.append(
                (
                    "catalog_primary_key",
                    "public",
                    table.name,
                    actual_pk_name or table.primary_key.name or "primary_key",
                    f"expected {expected_pk} actual {actual_pk}",
                )
            )

        # Foreign keys: columns, referred table/columns, actions, match, deferrability.
        actual_fks = {
            row["constraint_name"]: row
            for row in actual_by_table_kind.get((table.name, "f"), [])
            if row["constraint_name"]
        }
        expected_fks = [
            constraint
            for constraint in table.constraints
            if isinstance(constraint, ForeignKeyConstraint) and constraint.name
        ]
        for constraint in expected_fks:
            name = constraint.name
            if name is None:  # the list above keeps named constraints only
                raise RuntimeError("a nameless foreign key reached the catalog comparison")
            actual = actual_fks.get(name)
            expected_cols = [column.name for column in constraint.columns]
            expected_ref_table = constraint.referred_table.name
            expected_ref_cols = [element.column.name for element in constraint.elements]
            expected_ondelete = _model_fk_action(constraint.ondelete)
            expected_onupdate = _model_fk_action(constraint.onupdate)
            expected_match = _model_fk_match(constraint.match)
            expected_deferrable = bool(constraint.deferrable)
            expected_initially = bool(getattr(constraint, "initially", None) == "DEFERRED")
            if actual is None:
                diffs.append(
                    (
                        "catalog_foreign_key_missing",
                        "public",
                        table.name,
                        name,
                        f"expected {expected_cols}->{expected_ref_table}.{expected_ref_cols}",
                    )
                )
                continue
            actual_cols = list(actual["columns"] or [])
            actual_ref_cols = list(actual["referred_columns"] or [])
            actual_ref_table = actual["referred_table"]
            actual_ondelete = _catalog_fk_action(actual["fk_ondelete"])
            actual_onupdate = _catalog_fk_action(actual["fk_onupdate"])
            actual_match = _catalog_fk_match(actual["fk_match"])
            actual_deferrable = bool(actual["deferrable"])
            actual_initially = bool(actual["initially_deferred"])
            if (
                expected_cols != actual_cols
                or expected_ref_table != actual_ref_table
                or expected_ref_cols != actual_ref_cols
                or expected_ondelete != actual_ondelete
                or expected_onupdate != actual_onupdate
                or expected_match != actual_match
                or expected_deferrable != actual_deferrable
                or expected_initially != actual_initially
            ):
                diffs.append(
                    (
                        "catalog_foreign_key",
                        "public",
                        table.name,
                        name,
                        (
                            f"expected {expected_cols}->{expected_ref_table}.{expected_ref_cols} "
                            f"ondelete={expected_ondelete} onupdate={expected_onupdate} "
                            f"match={expected_match} deferrable={expected_deferrable} "
                            f"initially={expected_initially}; "
                            f"actual {actual_cols}->{actual_ref_table}.{actual_ref_cols} "
                            f"ondelete={actual_ondelete} onupdate={actual_onupdate} "
                            f"match={actual_match} deferrable={actual_deferrable} "
                            f"initially={actual_initially}"
                        ),
                    )
                )

        # Unique constraints: columns, deferrability.
        actual_uniques = {
            row["constraint_name"]: row
            for row in actual_by_table_kind.get((table.name, "u"), [])
            if row["constraint_name"]
        }
        expected_uniques = [
            constraint
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint) and constraint.name
        ]
        for constraint in expected_uniques:
            name = constraint.name
            if name is None:  # the list above keeps named constraints only
                raise RuntimeError("a nameless unique constraint reached the catalog comparison")
            actual = actual_uniques.get(name)
            expected_cols = [column.name for column in constraint.columns]
            expected_deferrable = bool(constraint.deferrable)
            expected_initially = bool(getattr(constraint, "initially", None) == "DEFERRED")
            if actual is None:
                diffs.append(
                    (
                        "catalog_unique_missing",
                        "public",
                        table.name,
                        name,
                        f"expected {expected_cols}",
                    )
                )
                continue
            actual_cols = list(actual["columns"] or [])
            actual_deferrable = bool(actual["deferrable"])
            actual_initially = bool(actual["initially_deferred"])
            if (
                expected_cols != actual_cols
                or expected_deferrable != actual_deferrable
                or expected_initially != actual_initially
            ):
                diffs.append(
                    (
                        "catalog_unique",
                        "public",
                        table.name,
                        name,
                        (
                            f"expected {expected_cols} deferrable={expected_deferrable} "
                            f"initially={expected_initially}; "
                            f"actual {actual_cols} deferrable={actual_deferrable} "
                            f"initially={actual_initially}"
                        ),
                    )
                )

        # Check constraints: name+presence. Postgres rewrites check expressions
        # (casts, IN->ANY, whitespace), and SQLAlchemy column-level checks live in
        # column.constraints, not table.constraints; definition comparison false-
        # positives on valid constraints, so this gate compares names only (spec §9
        # fallback). A same-name definition drift is an accepted blind spot.
        actual_checks = {
            row["constraint_name"]: row
            for row in actual_by_table_kind.get((table.name, "c"), [])
            if row["constraint_name"]
        }
        expected_checks: dict[str, CheckConstraint] = {}
        for constraint in table.constraints:
            if isinstance(constraint, CheckConstraint) and isinstance(constraint.name, str):
                expected_checks[constraint.name] = constraint
        for column in table.columns:
            for constraint in column.constraints:
                if isinstance(constraint, CheckConstraint) and isinstance(constraint.name, str):
                    expected_checks.setdefault(constraint.name, constraint)
        for name in expected_checks:
            if name not in actual_checks:
                diffs.append(
                    (
                        "catalog_check_missing",
                        "public",
                        table.name,
                        name,
                        "expected check constraint",
                    )
                )
        for name, actual in actual_checks.items():
            if name not in expected_checks:
                diffs.append(
                    (
                        "catalog_check_unexpected",
                        "public",
                        table.name,
                        name,
                        str(actual.get("definition") or ""),
                    )
                )

    return diffs


def diff_against_models(
    config: Config, connection: Connection, metadata: MetaData | None = None
) -> list[Any]:
    """What alembic would still have to do for the database to match the schema.

    An empty list means the database equals ``metadata`` — the models' by
    default, which is the gate that keeps the two schema paths (the replayed
    history, the models-built tests) saying the same thing; the bootstrap
    passes the baseline revision's reflected replay instead (design D4,
    CodeRabbit round 1, 2026-11-01). The comparison runs with the same
    switches an autogenerate draft runs with, so the gate proves what a
    draft would see. The models register here first: the default target
    brings its own table set instead of trusting the caller's import graph.
    """
    register_models()
    target = metadata if metadata is not None else Base.metadata
    context = MigrationContext.configure(
        connection,
        opts={"compare_type": True, "compare_server_default": True, "compare_nullable": True},
    )
    return list(compare_metadata(context, target)) + catalog_diffs(target, connection)
