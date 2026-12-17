"""The prompts payloads: the list row, the editor's detail, the save, the diff.

The bundled template is the base layer every read shows (``bundled_content``
in the detail, ``bundled_summary`` in the list); the override is the user's
delta on top, and ``effective_content`` is the source a render would use —
the override's text when one is in force, the bundled template otherwise.
"""

from datetime import datetime  # noqa: TC003
from typing import Literal
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel


class PromptVariable(BaseModel):
    """One variable of the template, with the sample value as its example."""

    name: str
    example: str


class PromptOverride(BaseModel):
    """The override in force for the scope: which tier answered, its content."""

    scope: Literal["global", "series", "novel"]
    content: str


class PromptSummary(BaseModel):
    """One bundled key in the list, with its override tiers as facts.

    ``override_novel`` is meaningful only when the read carried a
    ``novel_id``; without one there is no novel tier to ask.
    ``override_series`` likewise rides the ``series_id`` read.
    ``series_inheritance`` is the key's declared series-tier policy
    (HeyDeer N3): the editor derives its series context from this row,
    never from a duplicated key list.
    """

    key: str
    novel_scopable: bool
    series_inheritance: Literal["inherit", "unconditional"] = "inherit"
    override_global: bool
    override_novel: bool
    override_series: bool = False
    bundled_summary: str


class PromptDetail(BaseModel):
    """One key as the editor shows it: the bundled source, the variable
    legend, the override in force, the source a render would use."""

    bundled_content: str
    variables: list[PromptVariable]
    override: PromptOverride | None
    effective_content: str


class PromptSave(BaseModel):
    """One override write, in exactly one scope.

    ``novel_id`` saves that novel's tier, ``series_id`` the series
    tier — at most one scope may be named; both absent or null saves
    the global tier.
    """

    content: str
    novel_id: UUID | None = None
    series_id: UUID | None = None


class PromptDiff(BaseModel):
    """The bundled template against the override in force for the scope."""

    bundled_content: str
    override_content: str | None


class PromptRevisionSummary(BaseModel):
    """One stored revision without its text: the history list's row.

    ``is_active`` names the revision whose text the scope currently
    saves — the newest one, and only while its content is the override
    in force. ``restored_from`` is set on a restore's own new revision.
    ``novel_id``/``series_id`` name the revision's own scope: a novel's,
    a series', or neither for the global tier.
    """

    id: UUID
    prompt_key: str
    novel_id: UUID | None
    series_id: UUID | None
    content_hash: str
    source: Literal["save", "restore", "backfill"]
    restored_from: UUID | None
    created_at: datetime
    is_active: bool


class PromptRevisionText(PromptRevisionSummary):
    """One revision with its full text, for the compare read."""

    content: str


class PromptRevisionCompare(BaseModel):
    """Two revisions side by side, in the order the caller asked."""

    first: PromptRevisionText
    second: PromptRevisionText


class PromptRefusal(BaseModel):
    """The save gate's 422 body: which rule refused, what it said, and the fact
    the cause named — ``line`` for a syntax error, ``name`` for an undefined
    variable or an unresolved include. A cause that names nothing carries
    neither key."""

    reason: str
    detail: str
    line: int | None = None
    name: str | None = None


class PromptRefusalBody(BaseModel):
    """The refusal's wire body: ``HTTPException`` nests the gate's payload
    under ``detail``, as every HTTPException does — the declared 422 model
    is this wrapper, not the flat payload the server never sends bare."""

    detail: PromptRefusal


class PromptKeyNotFound(BaseModel):
    """The 404 body: no bundled prompt carries the key."""

    detail: str


class ValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so the
    documented 422 union covers both bodies a route can answer with."""

    loc: list[str | int]
    msg: str
    type: str


class PromptPreviewBody(BaseModel):
    """The preview's optional body: the editor draft to render.

    Absent (or carrying no ``content``) previews the saved effective source.
    ``novel_id`` rides the query string, beside the other reads; the body is
    the POST's optional draft — a browser's ``fetch`` refuses a GET body, so
    the render computation posts.
    """

    content: str | None = None


class PromptVariableProvenance(BaseModel):
    """One declared variable: its sample value, and whether the source reads it.

    ``used`` is the AST's own verdict — a load context in the parsed source —
    so a variable the source names inside a comment-style construct counts
    as little as the render itself counts it.
    """

    name: str
    value: str
    used: bool


class PromptPreviewDiagnostics(BaseModel):
    """What the render found beyond the text: its size and the contract's verdict.

    ``contract_ok`` is ``None`` for a key without a contract, ``False`` for a
    draft that renders but would fail its key's save-time gate — the preview
    shows both facts, the refusal stays the save's.
    """

    chars: int
    lines: int
    contract_ok: bool | None


class PromptPreview(BaseModel):
    """The editor's preview: the rendered text, the provenance, the diagnostics."""

    rendered: str
    variables: list[PromptVariableProvenance]
    diagnostics: PromptPreviewDiagnostics


class PromptLiveTestBody(BaseModel):
    """The live test's body: the editor draft (absent = the saved effective)
    and the scope. ``series_id`` rides beside ``novel_id`` when the volume
    inherits that series' voice — the chain then resolves novel ->
    series -> global exactly as the production render does. An absent
    body altogether tests the saved effective too."""

    content: str | None = None
    novel_id: UUID | None = None
    series_id: UUID | None = None


class PromptCodedDetail(BaseModel):
    """The live test's coded face: the code the surfaces localize, then the
    face's own fact — its sentence (``detail``) on the sentence faces, the
    two widths (``stored``/``found``) on the embedding mismatch, and neither
    on a code-only face (a missing model with no sentence, no context)."""

    code: str
    detail: str | None = None
    stored: int | None = None
    found: int | None = None


class PromptCodedError(BaseModel):
    """The live test's HTTP faces (409, 429, 502, 503): the coded detail body."""

    detail: PromptCodedDetail


class ValidationBody(BaseModel):
    """The framework's own 422 body, mirrored for the union beside the
    refusal — FastAPI builds its schema from a dict, so nothing imports."""

    detail: list[ValidationItem]
