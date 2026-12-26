"""Request and response shapes for the knowledge capability."""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID  # noqa: TC003

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, computed_field

from app.kernel.contracts.voice_profile_schemas import (
    VoiceProfileReadBase,
    VoiceProfileUpdateBase,
)

if TYPE_CHECKING:
    from app.capabilities.knowledge.extraction import AnalysisPlan


class KnowledgeErrorRead(BaseModel):
    """The knowledge refusals' wire body: ``HTTPException`` nests its
    sentence under ``detail`` — the relation-exists 409s are this shape,
    never a bare string."""

    detail: str


class KnowledgeValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so the
    documented 422 union covers both bodies a route can answer with."""

    loc: list[str | int]
    msg: str
    type: str


class KnowledgeValidationBody(BaseModel):
    """The framework's own 422 body, mirrored for the unions beside the
    coded refusals — FastAPI builds its schema from a dict, so nothing
    imports."""

    detail: list[KnowledgeValidationItem]


class RelationRowRefusalDetail(BaseModel):
    """A relation-line refusal's facts: the code, its sentence and the
    sent row it names — the create-by-hand door's row refusals."""

    code: Literal["relation-limit", "relation-target-invalid", "relation-duplicate"]
    detail: str
    row: int


class RelationRowRefusalBody(BaseModel):
    """The row refusal's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: RelationRowRefusalDetail


class EntityInvalidRefusalDetail(BaseModel):
    """The field refusal's facts: the code, its sentence and the field
    it names."""

    code: Literal["entity-invalid"]
    detail: str
    field: str


class EntityInvalidRefusalBody(BaseModel):
    """The field refusal's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: EntityInvalidRefusalDetail


class DocumentEmptyDetail(BaseModel):
    """The empty upload's facts: the code and its sentence."""

    code: Literal["document-empty"]
    detail: str


class DocumentEmptyBody(BaseModel):
    """The empty upload's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: DocumentEmptyDetail


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    created_at: datetime
    # NULL for rows ingested before the column existed; the list shows
    # nothing for them. The count is not a column: it is the grouped
    # query's answer, which every builder copies in over the default —
    # validate-then-model_copy is the seam, so the default is what a
    # Document row alone can say (it carries no passages of its own).
    byte_size: int | None
    chunk_count: int
    # Outside the active generation (spec §5.4): the flag the sources page
    # and the state read agree on. A stale document still searches — inside
    # its own generation — but the active one does not see it.
    stale: bool

    @classmethod
    def of(cls, row: Any, chunk_count: int, stale: bool = False) -> DocumentRead:
        """Build a read from a row plus its passage count (required) and its
        stale flag (defaulted: a caller that has not read the generation
        states the row's own face, which alone says nothing about staleness)."""
        return cls(
            id=row.id,
            title=row.title,
            created_at=row.created_at,
            byte_size=row.byte_size,
            chunk_count=chunk_count,
            stale=stale,
        )


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)


class SearchHit(BaseModel):
    chunk_id: UUID
    document_id: UUID
    document_title: str
    text: str
    score: float


class ChunkRead(BaseModel):
    """One passage of a document, for browsing its chunks in order.

    The read carries no embedding: the vector stays in the store, and
    the picker needs the text, the place in the document and the id an
    attach names."""

    id: UUID
    document_id: UUID
    position: int
    text: str
    created_at: datetime


class ReembedAccepted(BaseModel):
    """The re-embed enqueue's whole answer: what to poll."""

    job_id: UUID


class JobLaneBusyDetail(BaseModel):
    """The re-embed lane's refusal facts: the code and the running job —
    the coded detail the surfaces localize."""

    code: Literal["job-lane-busy"]
    job_id: UUID


class JobLaneBusyBody(BaseModel):
    """The re-embed lane's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: JobLaneBusyDetail


class SearchMismatchDetail(BaseModel):
    """The search refusal's facts when the corpus sits in another model's
    generation: the code and the two widths — the coded detail the
    surfaces localize."""

    code: Literal["embedding-mismatch"]
    stored: int
    found: int


class CodedSentenceDetail(BaseModel):
    """The coded refusal's facts with their sentence: the code and, when
    the refusal carries one, its sentence — the search door's other
    refusals (not-configured, the user's own AI switch, the lost key).
    The code set is closed so the mismatch answer cannot slip through
    this branch without its widths."""

    code: Literal["embedding-not-configured", "ai-disabled", "key-unavailable"]
    detail: str | None = None


class SearchRefusalBody(BaseModel):
    """The search door's refusal wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: SearchMismatchDetail | CodedSentenceDetail


class DocumentNotConfiguredDetail(BaseModel):
    """The upload door's missing-model facts: the code and, when the
    refusal carries one, its sentence — the not-configured payload and
    the user's own AI switch, never the mismatch widths."""

    code: Literal["embedding-not-configured", "ai-disabled"]
    detail: str | None = None


class DocumentRefusalBody(BaseModel):
    """The upload door's coded refusal wire body: the mismatch facts or
    the missing-model facts nested under ``detail``, as every
    ``HTTPException`` body is."""

    detail: SearchMismatchDetail | DocumentNotConfiguredDetail


class LlmNotConfiguredDetail(BaseModel):
    """The job lanes' missing-model facts: the code and, when the
    refusal carries one, its sentence — the not-configured payload and
    the user's own AI switch, beside the lane-busy code the same 409
    answers with."""

    code: Literal["llm-not-configured", "ai-disabled"]
    detail: str | None = None


class LlmNotConfiguredBody(BaseModel):
    """The job lanes' missing-model wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: LlmNotConfiguredDetail


class EmbeddingNotConfiguredDetail(BaseModel):
    """The re-embed lane's missing-model facts: the code and, when the
    refusal carries one, its sentence — the not-configured payload and
    the user's own AI switch."""

    code: Literal["embedding-not-configured", "ai-disabled"]
    detail: str | None = None


class EmbeddingNotConfiguredBody(BaseModel):
    """The re-embed lane's missing-model wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: EmbeddingNotConfiguredDetail


class NovelNotFoundDetail(BaseModel):
    """The absent-novel refusal's facts on entity create: the code and its
    sentence."""

    code: Literal["not-found"]
    detail: str


class NovelNotFoundBody(BaseModel):
    """The absent-novel wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: NovelNotFoundDetail


class KeyUnavailableDetail(BaseModel):
    """The lost-key facts: the code and the sentence naming the row
    whose key its tier cannot produce."""

    code: Literal["key-unavailable"]
    detail: str


class KeyUnavailableBody(BaseModel):
    """The lost-key wire body: the facts nested under ``detail``, as
    every ``HTTPException`` body is."""

    detail: KeyUnavailableDetail


class EmbeddingJobRead(BaseModel):
    """The last re-embed job, as the state read carries it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    progress: int | None
    error: str | None
    total_documents: int


class EmbeddingStateRead(BaseModel):
    """The corpus's position: which generation serves, what is stale, what
    the last re-embed job did. The settings section reads this one endpoint."""

    model_config = ConfigDict(from_attributes=True)

    source: Literal["profile", "environment", "none"]
    profile_id: UUID | None
    profile_name: str | None
    generation: UUID | None
    stale_documents: int
    total_documents: int
    job: EmbeddingJobRead | None


class PlannedSegmentRead(BaseModel):
    """One planned provider call's slice: which chapter, which span, which call."""

    chapter_id: UUID
    position: int
    title: str
    start: int
    end: int
    chars: int
    call: int


class AnalysisPlanRead(BaseModel):
    """One analysis's read-only plan: the retry frame, estimated cost and slices."""

    analysis: str
    planned_calls: int
    max_calls: int
    answer_retries: int
    job_attempts: int
    estimated_cost_usd: float | None
    segments: list[PlannedSegmentRead]
    plan_digest: str


def plan_read(plan: AnalysisPlan) -> AnalysisPlanRead:
    """The preview's read shape for one computed analysis plan."""
    return AnalysisPlanRead(
        analysis=plan.analysis,
        planned_calls=plan.planned_calls,
        max_calls=plan.max_calls,
        answer_retries=plan.answer_retries,
        job_attempts=plan.job_attempts,
        estimated_cost_usd=plan.estimated_cost_usd,
        segments=[
            PlannedSegmentRead(
                chapter_id=segment.chapter_id,
                position=segment.position,
                title=segment.title,
                start=segment.start,
                end=segment.end,
                chars=segment.end - segment.start,
                call=segment.call,
            )
            for segment in plan.segments
        ],
        plan_digest=plan.plan_digest,
    )


class PlanRefusalDetail(BaseModel):
    """A plan refusal's facts: the stale, budget or prompt-refusal code and sentence."""

    code: Literal["proposal-stale", "budget-refused", "prompt-refused"]
    detail: str | None = None


class PlanRefusalBody(BaseModel):
    """A plan refusal's wire body: the facts nested under ``detail``."""

    detail: PlanRefusalDetail


class ExtractionRequest(BaseModel):
    """Which chapter of the novel the worker should read, and its confirmation."""

    chapter_id: UUID
    plan_digest: str | None = None


class ConsistencyRequest(BaseModel):
    """The consistency enqueue's optional confirmation digest."""

    plan_digest: str | None = None


class ExtractionAccepted(BaseModel):
    """The enqueue's whole answer: what to poll."""

    job_id: UUID


class ConsistencyAccepted(BaseModel):
    """The check's enqueue answer: what to poll."""

    job_id: UUID


class EntityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # Exactly one owner (Contract 2.6): a volume row names its novel, a
    # series canon row names its series instead - one of the two is null.
    novel_id: UUID | None
    series_id: UUID | None = None
    overrides_entity_id: UUID | None = None
    name: str
    type: str
    aliases: list[str]
    tags: list[str]
    content: str
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def scope(self) -> Literal["series", "volume"]:
        """The tier the row stands in, derived from its owner: series
        canon rows (series_id set) read series, every novel row - plain
        or overlay - reads volume."""
        return "series" if self.series_id is not None else "volume"


class EntityDemoteRequest(BaseModel):
    """The demote's whole ask: the volume the canon row moves into. The
    target must belong to the canon row's series, else the service
    refuses by name (422) before any blocker arithmetic."""

    target_novel_id: UUID


class EntityOverrideCreate(BaseModel):
    """The overlay's initial body: every field optional, an absent one
    copies the canon row it shadows, so a bare customize starts from the
    canon text and edits from there."""

    content: str | None = None
    aliases: list[str] | None = None
    tags: list[str] | None = None


class KnowledgeCanonBlockerRead(BaseModel):
    """One volume holding against a canon move: its id, the total count
    and the overlay/relation split behind it (the kernel CanonBlockers
    wire shape)."""

    novel_id: UUID
    count: int
    overlay_count: int
    relation_count: int


class KnowledgeCanonConflictRead(BaseModel):
    """The 409 body of a canon conflict (demote, referenced-canon
    delete/merge): the sentence, how much canon stands in play, and the
    volumes whose overlays or edges reference it."""

    detail: str
    canon_count: int = 0
    blockers: list[KnowledgeCanonBlockerRead] = []


class EntityUpdate(BaseModel):
    """The PATCH body: only the fields present are the change.

    ``None`` is ambiguous by shape alone — an absent field and a cleared
    content both look like None — so the service reads
    ``model_fields_set`` to tell a carried change from a missing one. The
    values are checked there, against the parse contract's vocabulary and
    the label rules: this schema carries the fields, the contract decides
    what a value may be. A carried ``null`` content clears the body.
    """

    name: str | None = None
    type: str | None = None
    aliases: list[str] | None = None
    tags: list[str] | None = None
    content: str | None = None


class VoiceProfileRead(VoiceProfileReadBase):
    """The character subject's row (contract 2.3): the kernel's one row
    shape — the shared core, the psychological block and the provenance
    — with the entity/novel scope fields. The field block lives once in
    the kernel contract (``voice_profile_schemas``); this seam keeps its
    own component name on the wire."""


class VoiceProfileUpdate(VoiceProfileUpdateBase):
    """The character PATCH body: editable fields only, meta read-only.

    Origin, prompt, shape, evidence and run facts are not carried here:
    a client sending them changes nothing, and a user PATCH records
    origin="user" (spec 5.4). The narrative-extension fields ARE carried
    so the service can refuse them for a character subject through the
    kernel validate_subject_fields rule (400), never silently ignore
    them. model_fields_set tells a carried change from a missing one.
    The field block is the kernel contract's
    (``voice_profile_schemas``); this seam keeps its own name.
    """


class RelationCreate(BaseModel):
    """The POST body of an edge: the other end, a free-text type, a note.

    The type is free text on purpose (D7) — the suggested vocabulary is a
    UI autocomplete, not an API constraint; the service checks blankness
    and length, and the refusal is the coded ``entity-invalid`` the create
    endpoint speaks, never the framework's field list. The ends are taken
    from the path and this body and are immutable afterwards.
    """

    to_entity_id: UUID
    relation_type: str
    note: str | None = None


class RelationLine(BaseModel):
    """One relation line of a create-by-hand body: the target row, its type,
    an optional note. The client resolved the target to an entity id before
    the request; the service still checks the row belongs to the novel.

    The type carries no schema bounds: a blank or over-long label is the
    service's ``entity-invalid`` refusal (coded, naming the field), not the
    framework's field list.
    """

    to_entity_id: UUID
    relation_type: str
    note: str | None = None


class EntityCreate(BaseModel):
    """The POST body of an entity: its fields and the relation lines to place.

    The values are checked by the service against the same contract the
    update path reads — the schema only carries them, so a refusal is the
    coded ``entity-invalid``, never the framework's field list.
    """

    novel_id: UUID
    name: str
    type: str
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    content: str = ""
    relations: list[RelationLine] = Field(default_factory=list)  # pyright: ignore[reportUnknownVariableType]


class SeriesEntityCreate(BaseModel):
    """The POST body of a series canon row: its fields and the relation
    lines to place, the volume create's shape without a novel. The
    values are checked by the service exactly as a volume create's are,
    and every relation line must land inside the series' scope."""

    name: str
    type: str
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    content: str = ""
    relations: list[RelationLine] = Field(default_factory=list)  # pyright: ignore[reportUnknownVariableType]


class RelationPatch(BaseModel):
    """The PATCH body of an edge: type and note only.

    The ends are immutable — moving an edge is delete plus create — so no
    field here could carry them. ``model_fields_set`` tells a carried
    ``null`` note (cleared) from an absent one (untouched). The type carries
    no schema bounds: a blank or over-long label is the service's coded
    ``entity-invalid``, the create endpoint's own answer.
    """

    relation_type: str | None = None
    note: str | None = None


class RelationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    from_entity_id: UUID
    to_entity_id: UUID
    relation_type: str
    note: str | None
    created_at: datetime


class EntityMerge(BaseModel):
    """The merge's whole ask: which row survives."""

    target_id: UUID


class ProposedRelationRead(BaseModel):
    """One proposed relation as review reads it: the target's name and the type.

    The stored proposals speak the extraction answer's keys (``target``,
    ``type``); the read shape names them target_name and relation_type, and
    both spellings validate."""

    model_config = ConfigDict(populate_by_name=True)

    target_name: str = Field(validation_alias=AliasChoices("target_name", "target"))
    relation_type: str = Field(validation_alias=AliasChoices("relation_type", "type"))


class SuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    novel_id: UUID
    chapter_id: UUID
    name: str
    type: str
    description: str | None
    relations: list[ProposedRelationRead]
    status: str
    created_at: datetime


class SkippedRelationRead(BaseModel):
    """A proposed relation accept could not place: the target's name as the
    proposal spelled it, the type as accept stores it — the stripped form
    a hand-added edge would carry, not the proposal's raw words."""

    target_name: str
    relation_type: str


class AcceptRead(BaseModel):
    """The accept's whole answer: the entity born, and the proposed relations
    that could not be placed. The skips are transient — the response carries
    them once (D8), the UI announces them, nothing persists them."""

    entity: EntityRead
    skipped_relations: list[SkippedRelationRead]


# The re-check's verdict, the kernel resolver's own vocabulary
# (``app.kernel.evidence.RESOLUTIONS``) as the read's type: the stored
# column is String(16), so the read re-binds it — the writer only ever
# stores one of these four.
Resolution = Literal["current", "shifted", "ambiguous", "stale"]


class EvidenceRead(BaseModel):
    """One finding's quote, as the read model answers it: the reading and its
    stored context, the scene it resolved in, the source version's content
    stamp and the re-check's verdict — ``stale`` derived when the scene is
    gone, the stored state otherwise."""

    quote: str
    prefix: str
    suffix: str
    scene_id: UUID
    source_hash: str
    resolution: Resolution


class FindingRead(BaseModel):
    id: UUID
    novel_id: UUID
    summary: str
    detail: str | None
    status: str
    # The run that found the finding; NULL for a row filed before the wave.
    run_id: UUID | None
    # The passages the finding rests on (PR 2): the resolved quotes and their
    # verdicts, composed by the service — a finding filed before the wave,
    # or one whose quotes resolved nowhere, reads an empty list.
    evidence: list[EvidenceRead]
    created_at: datetime


class UsageRead(BaseModel):
    """One run's usage record, read from the run's aggregated snapshot
    columns (contract 2.1, design section 6.3). A figure is NULL when any
    counted attempt did not report it — unknown is never read as zero. A
    deterministic run (no provider call) reads calls/errors 0 with every
    figure NULL."""

    calls: int
    errors: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None


class RunSourceRead(BaseModel):
    """One input source's metadata: never the stored text."""

    scene_id: UUID
    content_hash: str
    char_count: int


class FindingRefRead(BaseModel):
    """One finding a run filed, by reference."""

    id: UUID
    summary: str
    status: str


class RunRead(BaseModel):
    """One analysis run: what it read, asked under, ran on, answered — and
    its one usage record. `findings_count` counts this run's findings (0 for
    extraction runs; their count is `outcome.suggestions`)."""

    id: UUID
    analysis: str
    novel_id: UUID | None
    job_id: UUID | None
    # The driving job's status; NULL when no lane drove the run or the job
    # row is gone — a run outlives the lane row by design.
    status: str | None
    prompt_key: str | None
    prompt_version: str | None
    schema_version: str | None
    provider_kind: str | None
    model: str | None
    model_revision: str | None
    outcome: dict[str, Any] | None
    sources_count: int
    findings_count: int
    usage: UsageRead
    created_at: datetime


class RunDetailRead(RunRead):
    """One run in full: source metadata and the findings it filed (empty for
    extraction runs — suggestions carry no run link in 2.1). No per-call
    list exists after the anonymous-usage cut."""

    sources: list[RunSourceRead]
    findings: list[FindingRefRead]
