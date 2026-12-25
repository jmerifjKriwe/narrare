"""Shared domain vocabulary: novels, chapters and scenes."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import ScopedRepository, UserOwned
from app.kernel.language_tag import LANGUAGE_TAG_MAX_LENGTH

AUTHOR_TYPOLOGIES = ("plotter", "pantser", "plantser")
"""The wizard's planning-style answers — the Stitch drafts' radio values.
A closed tuple in code, the ENTITY_TYPES shape: setup's request schema and
writing's novel update validate against this one home (W4 §5), and the UI
maps each value to its localized label."""

AI_ROLES = ("archivar", "coautor", "lektor", "sparring")
"""The wizard's AI-role answers, the same shared shape as AUTHOR_TYPOLOGIES."""

CANON_STRICTNESS_MIN = 1
CANON_STRICTNESS_MAX = 5
"""How strictly the AI holds the canon: the wizard's one-to-five track."""

DRAMATIC_FORM_MAX_LENGTH = 80
"""The dramatic form stays a free string until the template wave pins its
vocabulary; the width is the column's own (String(80))."""

WORD_GOAL_MIN = 1
WORD_GOAL_MAX = 2_147_483_647
"""Every word goal's bounds — the book's target, the chapter's, the user's
daily: a goal counts from one, and the ceiling is the Integer column's own
(2**31 - 1), so a larger goal is a 422 at the gate, not an int32 overflow
at the write."""


class Novel(UserOwned):
    __tablename__ = "novels"
    # One number per volume inside a series (Contract 2.6, Decision 4 = A):
    # gaps (1 and 3) and unnumbered spin-offs (NULL volume) stand, a second
    # "Band 1" in the same series does not. The partial form keeps
    # standalone books — and linked books without a number — outside it.
    __table_args__ = (
        Index(
            "uq_novels_series_volume",
            "series_id",
            "series_volume",
            unique=True,
            postgresql_where=text("series_id IS NOT NULL AND series_volume IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(200))
    genre: Mapped[str | None] = mapped_column(String(80))
    blurb: Mapped[str | None] = mapped_column(Text)
    # The export's front matter. The language is a BCP-47-ish code (`de`,
    # `en`), any well-formed tag the registry's width allows; both are
    # nullable — a novel without an answer does not lie.
    author: Mapped[str | None] = mapped_column(String(200))
    language: Mapped[str | None] = mapped_column(String(LANGUAGE_TAG_MAX_LENGTH))
    # The setup wizard's per-novel answers. All nullable: a novel without an
    # answer does not lie. The vocabularies and bounds above are the one home
    # setup's request and writing's novel update validate against; the
    # template wave pins ``dramatic_form``.
    target_words: Mapped[int | None] = mapped_column()
    author_typology: Mapped[str | None] = mapped_column(String(40))
    dramatic_form: Mapped[str | None] = mapped_column(String(80))
    ai_role: Mapped[str | None] = mapped_column(String(40))
    canon_strictness: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    # The export's trace: set by every successful export (WP6 D1) and by
    # nothing else — no ``onupdate`` — so an edit makes it honestly stale.
    last_exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The shelf's tracking answers (W3), all nullable — a novel without an
    # answer does not lie. ``status`` is the writing state the shelf's pill
    # names (``draft``, ``revision``, ``final``); the vocabulary is checked
    # at the writing service boundary, not by the column.
    status: Mapped[str | None] = mapped_column(String(20))
    # The series this volume belongs to. SET NULL: a series going away
    # ungroups its books, it does not take them with it.
    series_id: Mapped[UUID | None] = mapped_column(ForeignKey("series.id", ondelete="SET NULL"))
    # The book's number within its series — meaningful only with a series
    # link, which the writing service boundary enforces.
    series_volume: Mapped[int | None] = mapped_column()
    # Whether this volume inherits the series' voice and prompt rules
    # (Contract 2.6): the continuation render carries the series tier
    # only while this stands. Default True: linking a book to a series
    # opts it into the shared voice unless the author says otherwise.
    inherit_series_voice: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    # When the book left the main grid; None is on the shelf. A timestamp,
    # not a flag, so the archive view can say when.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NovelRepository(ScopedRepository[Novel]):
    """Novels through the narrowed base: every read is user-scoped.

    The commit always stays with the caller, as everywhere.
    """

    model = Novel

    async def get(self, novel_id: UUID) -> Novel | None:
        """The row, scoped: another user's novel answers as absent."""
        return await self.session.scalar(self.query().where(Novel.id == novel_id))

    async def get_key_share_locked(self, novel_id: UUID) -> Novel | None:
        """The row, scoped and locked FOR KEY SHARE, refreshed under the lock.

        The enqueue race guard against book deletion: a concurrent delete
        takes FOR UPDATE on the novel row, which conflicts with this lock;
        the enqueue rechecks existence under it and holds it through its job
        insert commit, so a delete either waits and then deletes the committed
        job, or commits first and the enqueue sees the novel gone. The lock is
        compatible with a running handler's foreign-key key-share lock and
        with other enqueues, so it never blocks the worker.
        """
        return await self.session.scalar(
            self.query()
            .where(Novel.id == novel_id)
            .with_for_update(key_share=True, read=True)
            .execution_options(populate_existing=True)
        )


class Chapter(UserOwned):
    __tablename__ = "chapters"
    # One number per chapter in a book: positions are allocated under the
    # parent's lock, and this is what makes the invariant the table's rather
    # than the caller's (#521). Deferrable, because a renumber (WP6: a
    # reorder, a delete's close-up) passes through states the plain form
    # refuses — the check belongs at commit, where the set is consistent.
    __table_args__ = (
        UniqueConstraint("novel_id", "position", deferrable=True, initially="DEFERRED"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    novel_id: Mapped[UUID] = mapped_column(ForeignKey("novels.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int]
    # The chapter's own word goal (W4 D8) — distinct from the book's
    # ``Novel.target_words``. Nullable: a chapter without a goal does not lie.
    target_words: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class Scene(UserOwned):
    """The prose unit under a chapter (W4 D1/D2): writing owns the scenes.

    Ownership is the chapters' shape — the row carries ``user_id`` itself and
    the chapter link reaches the novel through it. A chapter going away takes
    its scenes with it (CASCADE); an empty chapter is a real state (D16).
    """

    __tablename__ = "scenes"
    # One number per scene in a chapter: the chapters invariant (#521), the
    # same deferrable form — a reorder passes through states the plain form
    # refuses, so the check belongs at commit, where the set is consistent.
    __table_args__ = (
        UniqueConstraint("chapter_id", "position", deferrable=True, initially="DEFERRED"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    chapter_id: Mapped[UUID] = mapped_column(ForeignKey("chapters.id", ondelete="CASCADE"))
    position: Mapped[int]
    # The empty title is the localized placeholder's state (design §5), not a
    # stored label; the prose starts empty the same way.
    title: Mapped[str] = mapped_column(String(200), default="")
    # Canonical `scene-prose/2` text: paragraphs, hard breaks, emphasis,
    # strong emphasis, thematic breaks and lists. The content pipeline owns
    # it on both sides; the service normalizes every write. The format
    # decision is ADR-106.
    body: Mapped[str] = mapped_column(Text, default="")
    # The drafted overline and in-story datetime: nullable label strings, the
    # ``TimelineEvent.date_label`` pattern — a label, not a timestamp. None is
    # the honest unset, the neutral the UI shows.
    setting: Mapped[str | None] = mapped_column(String(200))
    story_time: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
