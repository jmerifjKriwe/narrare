"""add run read indexes

Revision ID: b9108c98649d
Revises: bed4cdecd2b1
Create Date: 2026-12-14 19:38:35.477938

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # pyright: ignore[reportUnusedImport]
import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "b9108c98649d"
down_revision: str | Sequence[str] | None = "bed4cdecd2b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Contract 2.1 (uniform run): the runs list read by novel, the per-run
    # usage aggregation over llm_calls (by run and by the job fallback) and
    # the per-run findings count. Indexes only — no column or table change.
    op.create_index(
        op.f("ix_analysis_runs_user_id_novel_id_created_at"),
        "analysis_runs",
        ["user_id", "novel_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_llm_calls_user_id_run_id"),
        "llm_calls",
        ["user_id", "run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_llm_calls_user_id_job_id"),
        "llm_calls",
        ["user_id", "job_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_consistency_findings_user_id_run_id"),
        "consistency_findings",
        ["user_id", "run_id"],
        unique=False,
    )


def downgrade() -> None:
    raise RuntimeError(
        "downgrade is not supported; restore the pre-migration dump (design D6, ADR-103)"
    )
