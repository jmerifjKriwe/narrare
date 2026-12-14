"""Writing-owned tables: the activity counter and the scene passages.

The atelier's banner reads the daily rows across the user's novels; the
chapter write path feeds them with the diff of the shelf's one whitespace
rule. A capability-owned table, the planning substrate's pattern: only
writing reads and writes it, so it lives here, not in the kernel's shared
contracts.

``scene_passages`` is the other writing-owned table: one link per library
passage (a knowledge ``Chunk``) an author attached to a scene. Writing owns
the scene lifecycle — delete, split, duplicate — so the links live beside
the scenes they hang off, foreign-keying the kernel contracts ``Scene``
and ``Chunk`` with CASCADE on both ends.
"""

from datetime import UTC, datetime
from datetime import date as date_type
from uuid import UUID, uuid4

from sqlalchemy import Date, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import UserOwned


class DailyWords(UserOwned):
    """One day's net words for one novel — the activity's honest delta.

    The composite primary key is the one-row-per-novel-per-day invariant;
    the write path upserts against it, so same-day writes accumulate in
    the database, never in a read-modify-write. ``words`` may go negative:
    a day that removed more text than it added shows the removal, not a
    floor of zero. The novel's foreign key cascades — a deleted book
    takes its activity with it, the chapters' own rule. The user key is
    the row's own (rule 4), so the atelier aggregate scopes without a
    join through the novel.
    """

    __tablename__ = "daily_words"

    novel_id: Mapped[UUID] = mapped_column(
        ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[date_type] = mapped_column(Date, primary_key=True)
    words: Mapped[int] = mapped_column(default=0)


class ScenePassage(UserOwned):
    """One library passage attached to one scene, in attach order.

    The link only: the passage text and its document stay on the knowledge
    chunk and document rows. Both ends cascade — deleting a scene takes
    its links, and deleting a document (through its chunks) takes the
    chips with it. The unique key ``(user_id, scene_id, chunk_id)`` is the
    one-attachment-per-scene invariant: the same chunk may attach to many
    scenes, and one document may contribute many passages to one scene.
    ``position`` is the attach order within the scene; detaching and
    re-attaching appends at the next number, which is how order changes.
    """

    __tablename__ = "scene_passages"
    __table_args__ = (UniqueConstraint("user_id", "scene_id", "chunk_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    scene_id: Mapped[UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"))
    chunk_id: Mapped[UUID] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    position: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
