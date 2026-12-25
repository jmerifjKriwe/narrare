"""Request and response shapes for the writing capability."""

from datetime import date as date_type  # noqa: TC003  Pydantic resolves these at runtime
from datetime import datetime  # noqa: TC003
from typing import Literal, cast
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.kernel.contracts.models import WORD_GOAL_MAX, WORD_GOAL_MIN
from app.kernel.errors import ErrorCode
from app.kernel.evidence.quotes import MAX_QUOTE_LENGTH


class WritingErrorRead(BaseModel):
    """The JSON body for missing resources and incomplete setup."""

    detail: str


class OrderMismatchDetail(BaseModel):
    code: ErrorCode = ErrorCode.ORDER_MISMATCH
    chapter_ids: list[UUID]


class OrderMismatchRead(BaseModel):
    """The 409 body for a chapter-order mismatch: the stored ids in position order."""

    detail: OrderMismatchDetail


class SceneOrderMismatchDetail(BaseModel):
    code: ErrorCode = ErrorCode.ORDER_MISMATCH
    scene_ids: list[UUID]


class SceneOrderMismatchRead(BaseModel):
    """The 409 body for a scene-order mismatch: the stored ids in position order."""

    detail: SceneOrderMismatchDetail


class NovelCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    genre: str | None = Field(default=None, max_length=80)
    blurb: str | None = None
    # The new-book dialog's word target (W3). The same shared bounds
    # SetupRequest carries (the kernel contract's WORD_GOAL_MIN/MAX): the
    # Integer column's own ceiling, so a larger goal is a 422 here, not an
    # int32 overflow at the insert. Absent keeps the shelf's honest neutral
    # — no guessed goal.
    target_words: int | None = Field(default=None, ge=WORD_GOAL_MIN, le=WORD_GOAL_MAX)


class NovelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    genre: str | None
    blurb: str | None
    author: str | None
    language: str | None
    # Derived, not stored: how long the novel is, counted from its
    # chapters — a chapter per row, a word per whitespace-separated
    # token of the trimmed body, an empty body worth nothing. The
    # defaults keep a novel with no chapters at zeros and old clients
    # reading the grown payload unbroken.
    chapter_count: int = 0
    word_count: int = 0
    created_at: datetime
    updated_at: datetime
    # The export's trace: set by every successful export and by nothing
    # else, so a metadata edit leaves it honestly stale — None until the
    # first export reads it.
    last_exported_at: datetime | None
    # The shelf's tracking answers (W3). ``status`` is the writing state
    # (draft|revision|final), None until the book says where it stands;
    # ``series_title`` is derived — the linked series' name, joined on
    # read, None when the book stands alone; ``archived_at`` is when the
    # book left the main grid, None while it is on the shelf.
    status: str | None = None
    series_id: UUID | None = None
    series_title: str | None = None
    series_volume: int | None = None
    # Whether this volume inherits the series voice/prompt rules
    # (Contract 2.6 Task 5); the column defaults True, so a linked book
    # inherits unless its settings say otherwise.
    inherit_series_voice: bool = True
    archived_at: datetime | None = None
    # The word pair's second figure: the target the wizard bound (or a
    # later dialog sets), read straight off the row. None until the book
    # carries one — the shelf then shows the count alone with an empty
    # track, never a guessed goal.
    target_words: int | None = None
    # The wizard's other per-novel answers (W4 §5), read straight off the
    # row — the book-settings surface edits what setup bound. None until
    # the book carries an answer; the defaults keep old clients unbroken.
    author_typology: str | None = None
    dramatic_form: str | None = None
    ai_role: str | None = None
    canon_strictness: int | None = None


class NovelUpdate(BaseModel):
    """The PATCH body: only the fields present are the change.

    ``None`` is ambiguous by shape alone — an absent field and a cleared
    author both look like None — so the service reads
    ``model_fields_set`` to tell a carried change from a missing one. The
    values are checked there, against the novel contract's trims and
    limits: this schema carries the fields, the contract decides what a
    value may be. A carried ``null`` clears author, genre, blurb or
    language; the title is never clearable.

    The shelf's fields (W3) ride the same rule: ``status`` answers to the
    vocabulary (draft|revision|final) at the service boundary,
    ``series_id`` must name a series the user owns, ``series_volume`` is
    a positive number that needs a series link, and ``archived_at`` is a
    timestamp — carrying one archives the book, carrying ``null``
    unarchives it.

    The wizard's per-novel answers (W4 §5) ride it too: ``target_words``
    and the four setup settings — typology, dramatic form, AI role, canon
    strictness — are checked at the service boundary against the kernel
    contract's shared vocabularies and bounds, the same constants setup's
    request validates against. A carried ``null`` clears the answer back
    to the honest unset; the book-settings dialog edits what setup bound.
    """

    title: str | None = None
    genre: str | None = None
    blurb: str | None = None
    author: str | None = None
    language: str | None = None
    status: str | None = None
    series_id: UUID | None = None
    series_volume: int | None = None
    # The series-voice opt-out (Contract 2.6 Task 5): carried only,
    # never clearable — a null is refused by name at the boundary.
    inherit_series_voice: bool | None = None
    archived_at: datetime | None = None
    target_words: int | None = None
    author_typology: str | None = None
    dramatic_form: str | None = None
    ai_role: str | None = None
    canon_strictness: int | None = None


class SeriesCreate(BaseModel):
    """One new series: the name the shelf groups its volumes by. The width
    is a novel title's own (the column's String(200)); the service trims
    and refuses a whitespace-only name — a series is named like a book."""

    title: str = Field(min_length=1, max_length=200)


class SeriesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str | None = None
    created_at: datetime
    updated_at: datetime
    # Derived, not stored: how many books the series groups, and how much
    # shared canon it owns (Contract 2.6 — counted through the kernel's
    # EffectiveCanonRepository, so the shelf never guesses it).
    volume_count: int = 0
    canon_count: int = 0


class SeriesVolumeRead(BaseModel):
    """One volume on the series canvas: the book's own facts plus its
    derived word count and its series-voice opt-out (Task 5)."""

    id: UUID
    title: str
    series_volume: int | None = None
    status: str | None = None
    word_count: int = 0
    target_words: int | None = None
    blurb: str | None = None
    inherit_series_voice: bool = True


class SeriesDetailRead(SeriesRead):
    """The series with its volumes in number order (unnumbered last)."""

    volumes: list[SeriesVolumeRead] = []


class SeriesUpdate(BaseModel):
    """The PATCH body: only the fields present are the change, the novel
    update's rule. A carried ``null`` description clears it; the title is
    trimmed and never clearable — a nameless series is refused by field
    at the service boundary."""

    title: str | None = Field(default=None, max_length=200)
    description: str | None = None


class CanonBlockerRead(BaseModel):
    """One volume holding against a series canon move: its id, the
    total count and the overlay/relation split behind it."""

    novel_id: UUID
    count: int
    overlay_count: int
    relation_count: int


class SeriesCanonConflictRead(BaseModel):
    """The 409 body of a series canon conflict: the sentence, how much
    canon the series owns, and the volumes blocking the move - the
    typed shape the delete and unlink doors answer with."""

    detail: str
    canon_count: int = 0
    blockers: list[CanonBlockerRead] = []


class SeriesDeleteRequest(BaseModel):
    """The DELETE body's canon choice (Contract 2.6, Decision 3 = A):
    with canon in play the caller names ``demote`` (with the surviving
    volume) or ``delete`` explicitly — the service refuses by name
    (409/422) instead of guessing."""

    canon_action: Literal["demote", "delete"] | None = None
    demote_to_novel_id: UUID | None = None


class ChapterCreate(BaseModel):
    # Empty is the honest default: the database stores no locale, the chapter
    # list shows the localized placeholder for an untitled chapter.
    title: str = Field(default="", max_length=200)


class ChapterUpdate(BaseModel):
    # The title keeps its rule: `None` is unchanged, `""` after the
    # service's trim is the honest unnamed — the chapter list's placeholder
    # is a rendering, not a value. The length is the schema's one refusal.
    # The prose lives on scenes now (W4 D1/D2): a chapter is a grouping
    # shell, so its body is no longer a field this door carries.
    title: str | None = Field(default=None, max_length=200)
    # The chapter's own word goal (W4 Task 19, D8/D20) — present-and-nullable
    # through ``model_fields_set``, the novel update's rule: an absent field
    # keeps the stored goal, a carried ``null`` clears it back to the honest
    # unset. The bounds are the kernel contract's shared word-goal pair, the
    # novel target's own; the service checks them at the boundary.
    target_words: int | None = None


class ChapterOrderUpdate(BaseModel):
    """The PUT chapter-order body: the whole rail, in its new order.

    Every chapter of the novel and nothing else — an arrangement is a
    permutation of the ids the book holds this moment, so the service
    compares the body against the stored set as one whole and refuses a
    stale one (a second tab's add, delete or repeat) with the current
    order, rather than reshape what the writer no longer sees.
    """

    chapter_ids: list[UUID]


class ChapterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    novel_id: UUID
    title: str
    position: int
    created_at: datetime
    updated_at: datetime
    # Derived from the chapter's scenes (W4 §5), not stored: how many
    # scenes the chapter groups and how long they are together — a word
    # per whitespace-separated token of each trimmed scene body. The
    # defaults keep an empty chapter at zeros (D16 — a real state) and
    # old clients reading the grown payload unbroken.
    word_count: int = 0
    scene_count: int = 0
    # The chapter's own word goal (W4 Task 19, D8) — distinct from the
    # book's ``target_words``, read straight off the row. None until the
    # writer sets one; the ribbon's pill then keeps the honest neutral.
    target_words: int | None = None


class SceneCreate(BaseModel):
    # Empty is the honest default, the chapters' own rule: the database
    # stores no locale, the scene list shows the localized placeholder for
    # an untitled scene. The prose starts empty the same way; the overline
    # and in-story label stay unset until the writer answers them.
    title: str = Field(default="", max_length=200)
    body: str = ""
    setting: str | None = Field(default=None, max_length=200)
    story_time: str | None = Field(default=None, max_length=200)


class SceneUpdate(BaseModel):
    """The PUT scene body: only the fields present are the change.

    Title and body keep the chapter's rule — ``None`` is unchanged, ``""``
    after the service's trim is the honest empty (the title's placeholder a
    rendering, the body emptied). The two labels are present-and-nullable
    like the novel's metadata: an absent field is no change, a carried
    ``null`` clears the label back to the honest unset. The service reads
    ``model_fields_set`` to tell a carried change from a missing one; the
    lengths are the schema's one refusal.

    The retired recovery marker ``preserve_replaced`` is refused with a
    4xx before any write — the recovery apply has its own endpoint
    (``SceneRecoveryApply``), so a marker from an older client can never
    pass as an ordinary write or believe it was honoured. Any other unknown
    field is ignored, the ordinary PUT's merge-base contract.
    """

    @model_validator(mode="before")
    @classmethod
    def _refuse_retired_marker(cls, data: object) -> object:
        if isinstance(data, dict) and "preserve_replaced" in data:
            raise ValueError(
                "preserve_replaced is not accepted by the scene PUT: "
                "use POST /api/writing/scenes/{scene_id}/recovery-apply"
            )
        return cast("object", data)

    title: str | None = Field(default=None, max_length=200)
    body: str | None = None
    setting: str | None = Field(default=None, max_length=200)
    story_time: str | None = Field(default=None, max_length=200)
    # The prose's stamp the writer's document was initialized from (the
    # read's ``body_version``). When carried on a body write, the write is a
    # compare-and-swap: a stamp that moved — another tab saved the body —
    # refuses as a 409 carrying the stored scene, so the stale body cannot
    # silently win. A metadata write ignores it (the stamp is the prose's),
    # and absence is the explicit overwrite the conflict face offers.
    expected_version: str | None = Field(default=None, max_length=64)


class SceneRecoveryApply(BaseModel):
    """The recovery apply body: the draft's whole text replaces the stored prose.

    The recovery reader's own door, separate from the ordinary PUT so an
    older server that does not know it answers 404 before any prose changes.
    ``expected_version`` is the prose stamp the compare read: carried, the
    apply is a compare-and-swap against the committed body under the book
    lock (a moved stamp answers 409 with the stored scene, writing neither
    text nor version); absent is the explicit overwrite the conflict face
    offers. The replaced body is preserved as a manual version in the same
    transaction.
    """

    body: str
    expected_version: str | None = Field(default=None, max_length=64)


class SceneSplitCreate(BaseModel):
    """The split body: the two prose slices and the new scene's title.

    The client computes the slices from canonical text and the backend
    canonicalizes each one again through the one scene profile, so a direct
    caller cannot store raw markers. ``before`` stays on the old scene (which
    keeps its title and labels); ``after`` becomes the new scene's body.
    ``expected_version`` is the old scene's ``body_version`` the caller wrote
    from: carried, it makes the split a compare-and-swap against the body
    read under the book's lock; absent is the explicit overwrite.
    """

    title: str = Field(default="", max_length=200)
    before: str = ""
    after: str = ""
    expected_version: str | None = Field(default=None, max_length=64)


class SceneSplitRead(BaseModel):
    """Both halves of one split: the shortened scene and the new one after it."""

    scene: SceneRead
    created: SceneRead


class SceneSplitUndo(BaseModel):
    """The undo body: the restored body, the row to remove and both stamps.

    ``next_scene_id`` is the scene the split created; the service refuses
    unless it is the old scene's immediate successor in the chapter.
    ``expected_version`` is the old scene's prose stamp and
    ``next_expected_version`` the created scene's — carried, a mismatch is
    the 409 that writes nothing; absent is the explicit overwrite.
    """

    body: str
    next_scene_id: UUID
    expected_version: str | None = Field(default=None, max_length=64)
    next_expected_version: str | None = Field(default=None, max_length=64)


class SceneContinue(BaseModel):
    """The continue body (W4 D5): the writer's optional instruction.

    An absent body, an empty object and a carried ``null`` are one behavior —
    today's continuation, no instruction. The bound is the chat question's own
    (``ChatRequest.question``: 1-2000 characters of the raw string, no trim):
    the schema's one refusal, a 422 naming the field before any stream starts.
    What the window cannot hold beside the scaffold is the builder's refusal,
    the coded budget frame — never a truncated instruction.
    """

    prompt: str | None = Field(default=None, min_length=1, max_length=2000)


class SceneOrderUpdate(BaseModel):
    """The PUT scene-order body: the whole chapter, in its new order.

    Every scene of the chapter and nothing else — an arrangement is a
    permutation of the ids the chapter holds this moment, so the service
    compares the body against the stored set as one whole and refuses a
    stale one (a second tab's add, delete or repeat) with the current
    order, rather than reshape what the writer no longer sees.
    """

    ids: list[UUID]


class SceneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chapter_id: UUID
    position: int
    title: str
    body: str
    setting: str | None
    story_time: str | None
    created_at: datetime
    updated_at: datetime
    # Derived, not stored: a word per whitespace-separated token of the
    # trimmed body, an empty body worth nothing — the shelf's one rule.
    word_count: int = 0
    # Derived, not stored: the prose's own stamp (the body's SHA-256), the
    # value a body write carries back as ``expected_version``. A title or
    # label edit leaves it alone, so only a second writer's prose moves it.
    body_version: str = ""


class ProposalCreate(BaseModel):
    """The rewrite-creation body: the selection, the instruction, the stamp.

    ``passage`` is the canonical selection text exactly as it stands in the
    scene body — the server resolves it to its unique occurrence and stores
    that occurrence as the proposal's base, so a passage that moved or now
    occurs twice refuses (409) instead of generating over a guess.
    ``instruction`` is the writer's optional rewrite instruction (the chat
    question's 1-2000 bound, ``SceneContinue``'s own) — the explicit user
    origin the proposal records. ``expected_version`` is the flush-first
    scene stamp (the read's ``body_version``): creation is a
    compare-and-swap at generation time. Accept, by contrast, carries no
    client stamp — the proposal's stored stamp is the compare value there.
    """

    passage: str = Field(min_length=1)
    instruction: str | None = Field(default=None, min_length=1, max_length=2000)
    expected_version: str = Field(min_length=1, max_length=64)


class ProposalHunkRead(BaseModel):
    """One hunk as the panel reads it: its region, replacement and decision.

    ``base_start``/``base_end`` offset into the proposal's ``base_passage``;
    ``quote`` is that exact base segment (empty for a pure insertion), so
    the base face needs no second derivation. ``replacement`` is the
    proposed canonical text, markers included, applied opaque on accept.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    proposal_id: UUID
    ordinal: int
    base_start: int
    base_end: int
    replacement: str
    quote: str
    prefix: str
    suffix: str
    status: Literal["pending", "accepted", "discarded"]
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ProposalRead(BaseModel):
    """One proposal with its hunks: the panel's read model (contract 2.2).

    ``body_version`` is the proposal's running compare-and-swap stamp — the
    scene stamp at generation, advanced by every accept this proposal
    made. ``job_id``/``run_id``/``source_version_id`` ride as values (the
    2.1/2.4 seams) and are null until those contracts cover writing runs.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    novel_id: UUID
    scene_id: UUID
    kind: str
    status: Literal["pending", "partially_applied", "applied", "discarded", "stale"]
    body_version: str
    base_passage: str
    base_start: int
    instruction: str | None
    prompt_version: str | None
    schema_version: str | None
    model_config_hash: str | None
    job_id: UUID | None
    run_id: UUID | None
    source_version_id: UUID | None
    created_at: datetime
    updated_at: datetime
    hunks: list[ProposalHunkRead] = Field(default_factory=list[ProposalHunkRead])


class ProposalCreateResult(BaseModel):
    """The creation answer: the stored proposal, or ``None`` for no change.

    A generation that returns the base passage unchanged diffs to zero
    hunks, and a proposal with no hunks is never stored (design section
    6): ``proposal`` is then null and the surface says so honestly instead
    of opening an empty panel.
    """

    proposal: ProposalRead | None


class ProposalStaleDetail(BaseModel):
    code: ErrorCode = ErrorCode.PROPOSAL_STALE
    proposal_id: UUID
    scene: SceneRead


class ProposalStaleRead(BaseModel):
    """The 409 body for a stale accept: the stored scene the proposal raced."""

    detail: ProposalStaleDetail


class HunkAlreadyDecidedDetail(BaseModel):
    code: ErrorCode = ErrorCode.HUNK_ALREADY_DECIDED
    proposal_id: UUID
    hunk_id: UUID


class HunkAlreadyDecidedRead(BaseModel):
    """The 409 body for a second decision on a decided hunk (exactly-once)."""

    detail: HunkAlreadyDecidedDetail


class CodedErrorDetailRead(BaseModel):
    """One coded refusal detail: the closed code, and its sentence when it has one."""

    code: ErrorCode
    detail: str | None = None


class CodedErrorRead(BaseModel):
    """The coded refusals' body create inherits from the kernel (409/502/503).

    The shape carries the create door's coded refusals:
    ``NotConfiguredError`` (409 ``llm-not-configured``/``ai-disabled``, no
    provider call ran), ``ProposalProviderError`` (502 ``provider-error``)
    and ``KeyUnavailableError`` (503 ``key-unavailable``, the saved key
    could not be retrieved — likewise no call ran). The proposal-specific
    409s carry their own detail models above.
    """

    detail: CodedErrorDetailRead


class SceneVersionCreate(BaseModel):
    """The manual-snapshot body: the author's optional word on the moment."""

    label: str | None = Field(default=None, max_length=120)


class SceneRestore(BaseModel):
    """The restore body: the flushed live prose stamp as the CAS guard.

    ``expected_version`` is the live scene's ``body_version`` the caller
    flushed its document to (design 6.2): carried, a moved stamp refuses
    the restore as a 409 carrying the stored scene; absent is the
    explicit overwrite, the update door's own rule.
    """

    expected_version: str | None = Field(default=None, max_length=64)


class SceneVersionRead(BaseModel):
    """One version's history metadata -- the list shape, without its text.

    ``is_live`` is derived by hash equality against the live scene,
    never by list position: several rows may carry the live text
    (A-B-A), and only the hash says which text the scene holds now.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scene_id: UUID
    novel_id: UUID
    kind: str
    label: str | None
    restored_from_version_id: UUID | None
    char_count: int
    content_hash: str
    created_at: datetime
    is_live: bool = False


class SceneVersionDetailRead(SceneVersionRead):
    """One version whole: its metadata plus the stored text it keeps."""

    text: str


class DisplacedSceneRead(BaseModel):
    """One rescue row's metadata: a displaced scene kept by a replacing import.

    ``id`` is the version row id, ``source_scene_id`` the original scene
    id; ``title``, ``chapter_id``, ``chapter_title`` and ``position``
    are the source scene and chapter metadata captured under the book lock.
    """

    id: UUID
    import_id: UUID
    source_scene_id: UUID
    title: str | None
    chapter_id: UUID | None
    chapter_title: str | None
    position: int | None
    char_count: int
    content_hash: str
    created_at: datetime


class DisplacedSceneDetailRead(DisplacedSceneRead):
    """One rescue row with the stored body it keeps."""

    text: str


class DisplacedSceneRestore(BaseModel):
    """The rescue restore body: the owned chapter to append the new scene to."""

    chapter_id: UUID


class DiffWordPairRead(BaseModel):
    """One token pair inside a changed paragraph pair (design 5.3A).

    ``kind`` is the token opcode the NORMAL-form diff decided
    (equal/replace/insert/delete) -- the face marks from it, never from
    stored-token equality, so a marker change on an unchanged word
    (``goodbye*`` -> ``goodbye`` inside an equal span) stays unmarked.
    The tokens are the stored ones, markers included; an empty side is
    a pure insertion/deletion token. ``*_sep_before`` is the stored
    whitespace immediately before the token on that side, so the face
    renders the paragraph's own line breaks instead of rejoining
    tokens with single spaces.
    """

    old: str
    new: str
    kind: str
    old_sep_before: str = ""
    new_sep_before: str = ""


class DiffHunkRead(BaseModel):
    """One derived paragraph hunk between two texts (design 5.3A).

    ``kind`` is one of equal/delete/insert/replace, over the normal
    forms; ``old_texts``/``new_texts`` are the stored block texts the
    hunk covers. ``word_pairs`` carries the token highlight only for a
    replace hunk: one list per paired paragraph (paired by position
    inside the hunk), each a list of token pairs. It is null for every
    other kind, over the per-paragraph token cap, over the total
    word-diff budget, on a replace run that is not cleanly 1:1, on a
    dissimilar pair (below the similarity threshold), and where
    stored and normal token counts cannot be mapped by position (a
    list block's markers) -- the hunk then reads as an honest
    paragraph-level replace, never a partial token diff.
    """

    kind: str
    old_start: int
    old_end: int
    new_start: int
    new_end: int
    old_texts: list[str]
    new_texts: list[str]
    word_pairs: list[list[DiffWordPairRead]] | None = None


class SceneDiffRead(BaseModel):
    """The derived diff between one version and another text (design 6.2).

    Nothing here is stored: the hunks are computed on read from the two
    texts. Over the paragraph cap the answer refuses honestly --
    ``too_large`` with no hunks and null counts, never a truncated
    diff dressed as a whole one; the counts are null then because they
    were not measured, not because they measured zero. A replace hunk
    counts its old paragraphs removed and its new ones added.
    """

    hunks: list[DiffHunkRead]
    paragraphs_added: int | None
    paragraphs_removed: int | None
    too_large: bool = False


class SceneCommentCreate(BaseModel):
    """The comment-create body: the remark, and for a passage comment the
    selected plain text plus its surrounding context.

    ``quote`` absent (or blank) is a scene-level comment: only the cited
    version binds it. ``context_before``/``context_after`` are
    disambiguation inputs only -- the resolver folds them against the
    cited text, and the server cuts and stores its own 32-char context;
    the client's words are never stored truth. The caps are the schema's:
    ``quote`` at the kernel's ``MAX_QUOTE_LENGTH`` (2000), ``body`` at
    10000 chars, an empty body refused. The context fields cap at 64
    chars: exactly the shipped client's selection window
    (``SELECTION_CONTEXT_CHARACTERS`` in the writing web anchor map),
    twice the 32-char context the server cuts and stores -- anything
    longer has no legitimate producer and only costs resolver fold work.
    """

    body: str = Field(min_length=1, max_length=10000)
    quote: str | None = Field(default=None, max_length=MAX_QUOTE_LENGTH)
    context_before: str | None = Field(default=None, max_length=64)
    context_after: str | None = Field(default=None, max_length=64)


class SceneCommentUpdate(BaseModel):
    """The comment-edit body: the remark's new wording, nothing else.

    The cited half (version, quote, context, offsets) never moves on a
    patch -- only ``body`` rides here.
    """

    body: str = Field(min_length=1, max_length=10000)


class SceneCommentRead(BaseModel):
    """One scene comment as the panel reads it: both state axes, the
    cited anchor, and the derived ``scene_moved``.

    ``anchor_state``/``checked_*`` are NULL for a scene-level comment.
    ``scene_moved`` is derived on read for scene-level comments (live
    hash beside the cited hash) -- never a stored verdict, and always
    false for a passage comment, whose anchor verdict is its own axis.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scene_id: UUID
    novel_id: UUID
    scene_version_id: UUID
    body: str
    state: str
    quote: str | None
    prefix: str | None
    suffix: str | None
    start_n: int | None
    end_n: int | None
    anchor_state: str | None
    checked_start_n: int | None
    checked_end_n: int | None
    scene_moved: bool = False
    created_at: datetime
    updated_at: datetime


class ScenePassageCreate(BaseModel):
    """The attach body: the library passage to link to the scene."""

    chunk_id: UUID


class ScenePassageRead(BaseModel):
    """One attached passage as the dock lists it: the link, the chunk's
    text and place in its document, the document's title, and the budget
    verdict — ``included`` is the packing helper's say-so over the scene's
    ordered texts, the same verdict the continuation packs by."""

    id: UUID
    scene_id: UUID
    chunk_id: UUID
    document_id: UUID
    document_title: str
    text: str
    chunk_position: int
    position: int
    included: bool


class SceneConflictDetail(BaseModel):
    code: ErrorCode = ErrorCode.SCENE_CONFLICT
    scene: SceneRead


class SceneConflictRead(BaseModel):
    """The 409 body for a stale scene write: the stored scene, so the
    writer's surface can name the other tab's copy without a second read."""

    detail: SceneConflictDetail


class ActivityPoint(BaseModel):
    """One day of the activity window: the date and the atelier's net words.

    The net is honest — a day that removed more text than it added carries
    a negative count, and a day without a row carries zero.
    """

    date: date_type
    words: int


class ActivityNovel(BaseModel):
    """One book's series over the same window as ``ActivityRead.points``.

    Dense and oldest-first, zero-days included, negative nets honest. On
    every day the books' words sum to the atelier point of that day.
    """

    novel_id: UUID
    title: str
    points: list[ActivityPoint]


class ActivityRead(BaseModel):
    """The atelier's activity across all the user's novels (W3).

    ``points`` cover the requested window oldest-first, zero-days
    included; ``streak_days`` counts consecutive days with a nonzero net
    ending today — or yesterday, which keeps the streak alive until the
    day after tomorrow without writing; ``weekly_average`` is the mean
    net words per day over ALL days of the window (zero-days in the
    basis), one decimal; ``today_words`` is today's net across novels.

    The daily goal (W4 row 25) is the user's own ``daily_goal_words`` —
    atelier scope, never a book target; ``None`` is the honest unset.
    ``goal_met`` is true exactly when a goal is stored and today's net
    reaches it; ``goal_remaining`` is what the day still owes,
    ``max(0, goal - today_words)`` — a negative day owes the goal plus
    the removal — and 0 when no goal is stored or the day is done.
    ``novels`` carries one dense series per book with a row inside the
    window, archived books included, ordered by ``novel_id``.
    """

    points: list[ActivityPoint]
    streak_days: int
    weekly_average: float
    today_words: int
    daily_goal_words: int | None
    goal_met: bool
    goal_remaining: int
    novels: list[ActivityNovel]


class ExportRequest(BaseModel):
    """One export: into a directory on disk, or as a ZIP download."""

    mode: Literal["path", "zip"]
    path: str | None = None


class ExportDone(BaseModel):
    """The receipt of a path export: where it went and how much."""

    path: str
    chapters: int
    entities: int


class ConflictRead(BaseModel):
    """One item the merge rules refused: which archive file, and why.

    `file` carries the archive-side path the parse stamped on the item —
    untrusted text, a plain string by contract. `code` is the stable key the
    receipt localizes, with `params` interpolated; `reason` is the technical
    detail, and the fallback for a code the client does not know.
    """

    model_config = ConfigDict(from_attributes=True)

    file: str
    reason: str
    code: str
    params: dict[str, str]


class NormalizationRead(BaseModel):
    """One construct the content profile changed on import, and what it became.

    `file` is the archive-side path, `surface` names the profile (`scene` or
    `entity`), and `construct`/`action` are the pipeline's stable keys.
    """

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    file: str
    surface: str
    # `construct` is BaseModel's own method name; the alias keeps the public
    # key while the attribute avoids the collision.
    construct_: str = Field(alias="construct", serialization_alias="construct")
    action: str


class ImportReportRead(BaseModel):
    """What one import did, per class — the engine's report, field by field.

    Every matched item lands in exactly one of new / revised / renamed /
    already_current; an item a conflict refused increments nothing.
    """

    model_config = ConfigDict(from_attributes=True)

    novel_id: UUID
    chapters_new: int
    chapters_revised: int
    chapters_already_current: int
    entities_new: int
    entities_revised: int
    entities_renamed: int
    entities_already_current: int
    relations_created: int
    relations_already_current: int
    unanchored_comments: int
    conflicts: list[ConflictRead]
    metadata_conflicts: list[str]
    normalizations: list[NormalizationRead]


class FieldRefusalRead(BaseModel):
    """One refused field inside a 422 body — `loc` names the request part."""

    loc: list[str]
    msg: str
    type: str


class FieldRefusalsRead(BaseModel):
    """The 422 body when the request breaks a field contract."""

    detail: list[FieldRefusalRead]


class ArchiveInvalidRead(BaseModel):
    """The 422 detail when the archive itself is unreadable or malformed."""

    code: Literal["archive_invalid"]
    file: str
    reason: str


class ImportRefusalsRead(BaseModel):
    """The import's 422 body: a refused field, or the offending archive file."""

    detail: list[FieldRefusalRead] | ArchiveInvalidRead
