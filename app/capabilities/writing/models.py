"""Writing-owned tables: the activity counter, the scene passages and the proposals.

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

``proposals`` and ``proposal_hunks`` are the stored AI-change contract
(roadmap 2.2): a generation over one passage of a scene lands as a proposal
with one hunk per changed paragraph region, and each hunk is accepted or
discarded explicitly, exactly once. The proposal carries the running
compare-and-swap stamp (``body_version``), the base passage its hunks are
offset into, and the run metadata copied onto it (rules 6-7); acceptance
re-derives the passage from the stored base plus the accepted set and
writes the scene under that stamp. ``job_id``/``run_id``/``source_version_id``
are plain values, no FK: the uniform-run (2.1) and scene-version (2.4) seams,
recorded here so those contracts gain a target without a reshape.

``scene_versions`` and ``scene_comments`` are the append-only history and
passage-anchored remarks (roadmap 2.4): versions snapshot scene bodies under
the same content-hash stamp proposals carry, and comments cite a version
whose passage anchors re-resolve on every landed body write.
"""

from datetime import UTC, datetime
from datetime import date as date_type
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import UserOwned

PROPOSAL_KINDS: tuple[str, ...] = ("rewrite",)
"""The proposal kinds the writing vocabulary names today: the rewrite
selection is the first consumer; variants, co-author and inline land as
later values of the same column, never as a schema change (design section 6)."""

PROPOSAL_STATUSES: tuple[str, ...] = (
    "pending",
    "partially_applied",
    "applied",
    "discarded",
    "stale",
)
"""The proposal lifecycle (design sections 6/7): ``stale`` is recorded when an
accept is refused for a stamp mismatch, so the surface can say so honestly
instead of re-deriving it."""

HUNK_STATUSES: tuple[str, ...] = ("pending", "accepted", "discarded")
"""The per-hunk decision vocabulary, mirroring ``EntitySuggestion.status``:
a decided hunk is consumed exactly once."""


SCENE_VERSION_KINDS = ("manual", "restore", "comment-anchor", "split", "import-replace")
"""The closed vocabulary of what made a scene version (design \u00a76.1)."""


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


class Proposal(UserOwned):
    """One stored AI change over one passage of one scene (contract 2.2).

    The generation ran over ``base_passage`` — the passage exactly as it
    stood in the canonical scene body at ``base_start`` when the proposal
    was made — and its hunks (``proposal_hunks``) are offset into that
    stored text, never into the live scene: every accept re-derives the
    current passage from the base plus the accepted set, so sequential
    accepts compose in any order and only an edit the proposal did not
    make moves the scene stamp away from ``body_version`` and stales it.
    ``body_version`` is that running stamp: the scene's stamp at
    generation, advanced to the new stamp after every accept this
    proposal made. The run linkage (``job_id``/``run_id``) and the 2.4
    seam (``source_version_id``) are UUID values without a foreign key,
    the ``ConsistencyFinding.run_id`` precedent — nullable until the
    uniform run covers writing runs. Both ends cascade: deleting the
    novel or the scene takes its proposals, and a proposal delete takes
    its hunks. No TTL (D9): pending proposals persist until decided.
    """

    __tablename__ = "proposals"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    novel_id: Mapped[UUID] = mapped_column(ForeignKey("novels.id", ondelete="CASCADE"), index=True)
    scene_id: Mapped[UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    # String(32), not the design table's String(16): ``partially_applied``
    # is 17 characters and would not fit the narrower column.
    status: Mapped[str] = mapped_column(String(32), default="pending")
    body_version: Mapped[str] = mapped_column(String(64))
    base_passage: Mapped[str] = mapped_column(Text)
    base_start: Mapped[int] = mapped_column(Integer)
    instruction: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[str | None] = mapped_column(String(64))
    model_config_hash: Mapped[str | None] = mapped_column(String(64))
    job_id: Mapped[UUID | None] = mapped_column(Uuid)
    run_id: Mapped[UUID | None] = mapped_column(Uuid)
    source_version_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class ProposalHunk(UserOwned):
    """One changed region of a proposal's base passage, decidable once.

    ``base_start``/``base_end`` offset into the proposal's stored
    ``base_passage``; ``replacement`` is the proposed canonical text for
    that region, stored and applied as opaque text — the apply path never
    re-parses it (design R2). ``quote`` is the exact base segment the hunk
    replaces (empty for a pure insertion) and ``prefix``/``suffix`` carry
    the surrounding context in the ``EvidenceSpan`` anchor shape, so a
    stale or ambiguous face can be named honestly later. ``ordinal`` is
    unique per proposal: the stable review order. The text never changes
    after creation; only ``status`` moves, pending to accepted/discarded,
    with ``decided_at`` recording the explicit user decision (rule 6).
    """

    __tablename__ = "proposal_hunks"
    __table_args__ = (UniqueConstraint("proposal_id", "ordinal"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    proposal_id: Mapped[UUID] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    base_start: Mapped[int] = mapped_column(Integer)
    base_end: Mapped[int] = mapped_column(Integer)
    replacement: Mapped[str] = mapped_column(Text)
    quote: Mapped[str] = mapped_column(Text)
    prefix: Mapped[str] = mapped_column(String(64))
    suffix: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class SceneVersion(UserOwned):
    """One append-only snapshot of a scene's stored body, in history order.

    The text is stored byte for byte and is never updated or deleted by
    editing: a restore appends a new row instead of rolling this one back.
    There is deliberately no unique key on the content hash -- A to B to A
    is three rows, three moments -- and the writer deduplicates only
    consecutively against the latest row. ``scene_id`` is a value, no FK
    (the ``SourceVersion`` Q2 choice): a split keeps the old id on the
    first half and an import revision replaces ids wholesale, so a
    cascading FK would silently delete history; the novel is the
    deletion unit. ``restored_from_version_id`` is likewise a plain
    value naming the version a restore came from.

    Rescue rows for a replacing import carry ``import_id`` plus the source
    scene and chapter metadata. The unique key one rescue row per displaced
    scene per import is the invariant; PostgreSQL treats NULL ``import_id``
    as distinct, so ordinary history rows are unaffected.
    """

    __tablename__ = "scene_versions"
    __table_args__ = (
        # The history read, newest first. The composite leads with
        # user_id, so the base's single-column index (and any separate
        # scene_id index) would answer no read it does not: the
        # composite below is the only index (the #749 precedent).
        Index(
            "ix_scene_versions_user_id_scene_id_created_at_id",
            "user_id",
            "scene_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        UniqueConstraint(
            "user_id",
            "novel_id",
            "import_id",
            "scene_id",
            name="uq_scene_versions_import_scene",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # Overrides ``UserOwned.user_id`` to drop the inherited ``index=True``:
    # the composite above already leads with user_id (issue #749).
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    novel_id: Mapped[UUID] = mapped_column(ForeignKey("novels.id", ondelete="CASCADE"))
    # The scene the text came from, as a value -- no FK (Q2, above).
    scene_id: Mapped[UUID] = mapped_column(Uuid)
    content_hash: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    restored_from_version_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    import_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    source_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_chapter_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    source_chapter_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


SCENE_COMMENT_STATES = ("open", "resolved")
"""The closed editorial-state vocabulary of a scene comment (design 6.3)."""


class SceneComment(UserOwned):
    """One authored remark on a scene, anchored to a passage or the scene.

    The cited half -- ``scene_version_id`` plus, for a passage comment, the
    server-cut ``quote``/``prefix``/``suffix`` and ``start_n``/``end_n`` in
    normal-form coordinates -- never moves after creation. ``anchor_state``
    is the resolver's verdict vocabulary (``current``/``shifted``/
    ``ambiguous``/``stale``) with its ``checked_*`` offsets in the live
    text; both are NULL for a scene-level comment, whose only binding is
    the cited version (``scene_moved`` is derived on read, never stored).
    ``state`` is the editorial axis (``open``/``resolved``), independent of
    the anchor verdict. ``scene_id`` is a value, no FK (the ``SceneVersion``
    Q2 choice); the cited version cascades from the novel through
    ``scene_version_id``'s FK, and deleting a comment never deletes the
    version it cites.
    """

    __tablename__ = "scene_comments"
    __table_args__ = (
        # The scene's comments in creation order. The composite leads
        # with user_id, so the base's single-column index would answer
        # no read it does not (the SceneVersion precedent).
        Index(
            "ix_scene_comments_user_id_scene_id_created_at",
            "user_id",
            "scene_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # Overrides ``UserOwned.user_id`` to drop the inherited ``index=True``:
    # the composite above already leads with user_id.
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    novel_id: Mapped[UUID] = mapped_column(ForeignKey("novels.id", ondelete="CASCADE"))
    # The scene the remark hangs off, as a value -- no FK (Q2, above).
    scene_id: Mapped[UUID] = mapped_column(Uuid)
    scene_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("scene_versions.id", ondelete="CASCADE")
    )
    body: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), default="open")
    # NULL quote = scene-level: no passage is cited, only the version.
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    prefix: Mapped[str | None] = mapped_column(String(64), nullable=True)
    suffix: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_n: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_n: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anchor_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    checked_start_n: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checked_end_n: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
