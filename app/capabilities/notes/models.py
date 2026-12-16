"""The scratchpad substrate: one thought per row, outside every novel.

A note is user-owned text with a type and free-form tags. It deliberately
carries no novel or series link (decision D3(a) of the 2.7 design): the
contract is a place for thoughts that belong to no book yet, so the row
shape is the novel-free user-owned shape the series grouping already
proves, with the Markdown body stored as plain text.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import UserOwned

NOTE_TYPES = ("idea", "concept", "question", "other")
"""The note types the scratchpad filters by. A short tuple in code, not a
PG enum and not a table: the set is fixed by the 2.7 contract, not by data.
"""


class Note(UserOwned):
    """One captured thought: optional title, typed, tagged, Markdown body.

    ``tags`` is a JSON column of normalized strings — no child table. The
    GIN index serves the containment tag filter the list answers in one
    query. ``title`` is nullable: an untitled capture is the quick path,
    and the list face shows such a note by its body.
    """

    __tablename__ = "notes"
    __table_args__ = (
        CheckConstraint(
            "note_type IN ('idea', 'concept', 'question', 'other')",
            name="ck_notes_note_type",
        ),
        Index("ix_notes_tags_gin", "tags", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # One of NOTE_TYPES.
    note_type: Mapped[str] = mapped_column(String(16), default="other")
    body: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
