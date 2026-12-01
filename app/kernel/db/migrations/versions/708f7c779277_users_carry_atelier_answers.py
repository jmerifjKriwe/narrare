"""users carry atelier answers

The atelier settings design (#905) moves the four wizard answers — the author
typology, the dramatic form, the AI role and the canon strictness — onto the
user row, the explicit source a new book inherits from. The shapes mirror the
novel's own columns and stay nullable: an unanswered atelier does not lie.

Existing installations keep their current inheritance answers: the backfill
copies each user's oldest novel (by ``created_at``; archived books count, as
``NovelRepository.oldest()`` counts them) into that user's row in one
statement. A user without a novel keeps NULLs.

The models carry the same change in the same commit
(``app/kernel/contracts/user.py``), so the models-vs-history gate stays equal.

Revision ID: 708f7c779277
Revises: 25f1cd5a386a
Create Date: 2026-12-01 19:13:20.582839

"""

from collections.abc import Sequence

import sqlalchemy as sa  # pyright: ignore[reportUnusedImport]
from alembic import op  # pyright: ignore[reportUnusedImport]

revision: str = "708f7c779277"
down_revision: str | Sequence[str] | None = "25f1cd5a386a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("author_typology", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("dramatic_form", sa.String(length=80), nullable=True))
    op.add_column("users", sa.Column("ai_role", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("canon_strictness", sa.Integer(), nullable=True))
    # One row per user, that user's oldest book: the exact source
    # ``NovelRepository.oldest()`` reads today. Archived books count; a user
    # with no novel matches nothing and keeps NULLs.
    op.execute("""
        UPDATE users u
        SET author_typology = n.author_typology,
            dramatic_form = n.dramatic_form,
            ai_role = n.ai_role,
            canon_strictness = n.canon_strictness
        FROM (
            SELECT DISTINCT ON (user_id)
                user_id, author_typology, dramatic_form, ai_role, canon_strictness
            FROM novels
            ORDER BY user_id, created_at ASC
        ) n
        WHERE u.id = n.user_id
    """)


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
