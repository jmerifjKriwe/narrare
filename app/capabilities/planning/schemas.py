"""Request and response shapes for scene-plan aggregates."""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PlanningErrorRead(BaseModel):
    """The JSON body for a missing chapter aggregate or a refused PUT."""

    detail: str


class SceneUpsert(BaseModel):
    """One scene of the PUT aggregate, by stable id.

    New scenes carry client-generated ids — the diff treats an id the
    chapter does not know and nobody else owns as a creation. The body
    carries no timestamps: those are the server's own.
    """

    id: UUID
    # Empty is the honest default, the chapters' rule: the dock's list shows
    # its own placeholder for an untitled scene. The length is the schema's
    # one refusal.
    title: str = Field(max_length=200)
    purpose: str = ""
    conflict: str = ""
    resolution: str = ""
    beats: list[str] = Field(default_factory=list[str])
    status: str = "planned"
    # The written scene this plan describes, when the writer linked one. The
    # link is the id, never the title: a rename or reorder keeps it.
    scene_id: UUID | None = None
    # An untouched automatic (backfill) link stays as the backfill left it;
    # carrying this claim is the writer reviewing it, and only a backfill
    # link changes source — a link the writer already owns is theirs.
    confirm_link: bool = False


class SceneAggregateUpdate(BaseModel):
    """The PUT body: the chapter's whole scene list, in its new order.

    ``expected_version`` is the chapter stamp the writer last read (the
    read's ``version_updated_at``). When carried, the save is a
    compare-and-swap: a stamp that moved refuses as a 409 carrying the
    server's current aggregate, so a stale whole-list write cannot clobber
    a newer one. Absent is the explicit overwrite — last-writer-wins, the
    answer the conflict face's named overwrite uses. The stamp is the
    server's tz-aware timestamp verbatim; a naive datetime is refused at the
    boundary, because it could never equal the server's aware value.
    """

    scenes: list[SceneUpsert] = Field(default_factory=list[SceneUpsert])
    expected_version: datetime | None = None

    @field_validator("expected_version")
    @classmethod
    def _stamp_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("expected_version must carry a timezone")
        return value


class ManuscriptSceneRead(BaseModel):
    """One written scene of the chapter, as the planning views list it: the
    manuscript's own order and title, with its derived word count. Planning
    reads this row; it never writes it."""

    id: UUID
    title: str
    position: int
    word_count: int


class SceneCountsRead(BaseModel):
    """The aggregate's counts, so the views never derive them.

    ``written`` is the manuscript's scenes; ``planned`` the plans that link
    one; ``unplanned`` the written scenes no plan links; ``planned_only``
    the plans without a link; ``backfill`` the links the one-time migration
    paired and the writer has not confirmed."""

    written: int
    planned: int
    unplanned: int
    planned_only: int
    backfill: int


class SceneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chapter_id: UUID
    scene_id: UUID | None
    link_source: str
    position: int
    title: str
    purpose: str
    conflict: str
    resolution: str
    beats: list[str]
    status: str
    created_at: datetime
    updated_at: datetime


class SceneAggregateRead(BaseModel):
    """The chapter's scenes in position order, with the version the dock
    compares its snapshot against: the chapter's own stamp, touched by
    every aggregate write.

    Two sources, one shape: ``manuscript_scenes`` lists the written scenes
    in manuscript order and ``scenes`` the plans (a linked one carries its
    ``scene_id``; an unlinked one is planned-only). ``counts`` names both
    sources so the views never derive them."""

    chapter_id: UUID
    manuscript_scenes: list[ManuscriptSceneRead]
    scenes: list[SceneRead]
    counts: SceneCountsRead
    version_updated_at: datetime


class SceneAggregateConflictRead(BaseModel):
    """The 409 body: the refusal sentence, and — when a conditional save
    met a moved stamp — the server's current aggregate, so the writer shows
    the fresh copy without a second round trip. The setup gate's 409 carries
    only the sentence; ``aggregate`` stays null there."""

    detail: str
    aggregate: SceneAggregateRead | None = None


class TimelineEventCreate(BaseModel):
    """The POST body: one event on the novel's timeline.

    The body carries no timestamps: those are the server's own. ``position``
    is the manual order (null leaves the event unordered, listed last);
    ``date_label`` is the optional free-text date; ``character_names`` are
    free-text names for now — no KB linkage in this slice.
    """

    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    chapter_id: UUID | None = None
    position: int | None = None
    date_label: str = Field(default="", max_length=200)
    character_names: list[str] = Field(default_factory=list[str])


class TimelineEventUpdate(BaseModel):
    """The PUT body: only the fields present are the change.

    A carried ``null`` clears ``chapter_id`` or ``position``; an absent
    field leaves it alone. Every other field is non-nullable — a carried
    null is a 422 at the boundary, never a NOT NULL violation on write.
    A blank title is refused, never stored.
    """

    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str = ""
    chapter_id: UUID | None = None
    position: int | None = None
    date_label: str = Field(default="", max_length=200)
    character_names: list[str] = Field(default_factory=list[str])


class TimelineEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    novel_id: UUID
    chapter_id: UUID | None
    title: str
    description: str
    position: int | None
    date_label: str
    character_names: list[str]
    created_at: datetime
    updated_at: datetime


class StoryboardChapterRead(BaseModel):
    """One chapter in its storyboard column: the effective stage, where the
    stage came from, and how closely the writing follows the plan.

    ``assignment_source`` is ``assigned`` when the writer set the stage by
    hand, ``suggested`` when the column is the position-ratio suggestion —
    a suggestion is computed, never persisted. ``sync_status`` is one of
    ``empty | planned | unplanned | deviated | completed | on_track``.
    """

    chapter_id: UUID
    title: str
    position: int
    word_count: int
    sync_status: str
    assignment_source: str
    stage_key: str


class StoryboardStageRead(BaseModel):
    """One storyboard column with the chapters standing in it."""

    model_config = ConfigDict(populate_by_name=True)

    key: str
    title_key: str
    from_ratio: float = Field(alias="from")
    to_ratio: float = Field(alias="to")
    chapters: list[StoryboardChapterRead] = Field(default_factory=list[StoryboardChapterRead])


class StoryboardRead(BaseModel):
    """The novel's whole storyboard: the structure and its staged chapters."""

    novel_id: UUID
    structure_id: str
    stages: list[StoryboardStageRead]


class StageAssignmentUpdate(BaseModel):
    """The PUT body: the chapter's new stage, a key of the current structure.
    The body carries no timestamps: those are the server's own."""

    stage_key: str = Field(min_length=1, max_length=64)


class RemapRequest(BaseModel):
    """The remap body: the target structure, and whether to apply it.

    ``confirm: false`` previews the mapping without writing a row;
    ``confirm: true`` writes the assignments plus the novel setting in one
    transaction — exactly the previewed mapping.
    """

    structure_id: str = Field(min_length=1, max_length=32)
    confirm: bool = False


class RemapEntry(BaseModel):
    """One chapter's move: the stage it stands in now, and the one the
    target structure suggests."""

    chapter_id: UUID
    from_stage: str
    to_stage: str


class RemapRead(BaseModel):
    """The remap answer: the target structure, whether it was applied, and
    the per-chapter mapping — preview and confirm agree chapter by chapter."""

    novel_id: UUID
    structure_id: str
    confirmed: bool
    mapping: list[RemapEntry]
