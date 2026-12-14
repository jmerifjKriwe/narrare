"""Embedding catalog/profile payloads, split out of schemas.py: catalog
entries, downloads, profile CRUD and activation. schemas.py re-exports
them, so existing import paths stand.
"""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from typing import Annotated, Any, Literal, cast
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag


class EmbeddingDeleteGuardDetail(BaseModel):
    """The in-use guard's facts: the sentence and the document count the
    refusal names."""

    detail: str
    count: int


class EmbeddingDeleteGuardBody(BaseModel):
    """The in-use guard's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: EmbeddingDeleteGuardDetail


class EmbeddingProfileSnapshotDetail(BaseModel):
    """The snapshot refusal's facts: the sentence and the hashed column
    the patch carried."""

    detail: str
    field: str


class EmbeddingProfileSnapshotBody(BaseModel):
    """The snapshot refusal's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: EmbeddingProfileSnapshotDetail


class EmbeddingDeleteBackstopDetail(BaseModel):
    """The FK backstop's facts: the sentence alone — the refusal the
    count could not see names no count."""

    detail: str


class EmbeddingDeleteBackstopBody(BaseModel):
    """The FK backstop's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: EmbeddingDeleteBackstopDetail


class EmbeddingNotReadyDetail(BaseModel):
    """The activation refusal's facts: the sentence, the entry's state
    and every missing file — the not-ready 409 names the gaps."""

    detail: str
    state: str
    problems: list[str]


class EmbeddingNotReadyBody(BaseModel):
    """The activation refusal's wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: EmbeddingNotReadyDetail


class CatalogEntryRead(BaseModel):
    """One catalog entry as the settings listing shows it: the catalog's row
    beside its state on this instance's disk.

    ``bytes`` is the pinned download size; ``downloaded_bytes`` is what is
    actually on disk — the partial's size while a download runs, the landed
    file's once it completed, ``None`` when nothing of the entry is there.
    ``state`` is ``unavailable`` for an entry whose pins are blank (the
    catalog cannot be verified against it and no download may be asked for),
    else ``absent``, ``partial`` or ``ready``.

    The card fields are the catalog's own display facts (2026-12-06
    amendment, A1): the i18n keys the card renders the name, the languages
    and the licence from (``None`` falls back to the raw id and codes), the
    technical ``variant`` label — never translated — and, where the
    2026-12-05 measurement derived them, the RAM and disk minimums in MiB.
    ``license_accepted_at`` is the manifest's own record: ``None`` is the
    honest unset, a present value is what the activation copies onto the
    profile.
    """

    id: str
    dimensions: int
    bytes: int
    languages: list[str]
    license_id: str
    license_requires_acceptance: bool
    batch_size: int
    state: Literal["absent", "partial", "ready", "unavailable"]
    downloaded_bytes: int | None
    label_key: str | None
    languages_key: str | None
    variant: str | None
    license_key: str | None
    license_url: str | None
    min_ram_mb: int | None
    min_disk_mb: int | None
    license_accepted_at: datetime | None


class DownloadRequest(BaseModel):
    """The download ask: the licence acceptance, for the entries that need one."""

    accept_license: bool = False


class DownloadAccepted(BaseModel):
    """The 202's answer: the job the UI polls for progress."""

    job_id: UUID


class EmbeddingProfileCreate(BaseModel):
    """One new endpoint profile: the OpenAI-shaped ``/embeddings`` form.

    An endpoint profile only — an ``onnx`` profile is born by activating a
    catalog entry, so the create's kind vocabulary is exactly this one
    name (the model column's rule: what a create may store is the schema's
    gate). ``api_key`` is write-only, like every key field; ``dimensions``
    is the optional truncation hint the endpoint may honour.
    """

    name: str = Field(min_length=1, max_length=120)
    kind: Literal["openai-compatible"] = "openai-compatible"
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str = ""
    model: str = Field(min_length=1, max_length=200)
    dimensions: int | None = Field(default=None, gt=0)


class EmbeddingEndpointProbeRequest(EmbeddingProfileCreate):
    """The probe's endpoint branch: the create form's fields, exactly as today.

    The same shape the create takes, because the form probes before it
    saves; the answer is a test result by value and no row ever appears.
    The branch declares no ``catalog_id`` field: the union's discriminator
    reads the raw body, and a body without a non-null ``catalog_id`` is
    this branch — so no marker column reaches the generated client type.
    """


class EmbeddingCatalogProbeRequest(BaseModel):
    """The probe's catalogue branch: the entry's id, by value — nothing else.

    The body is exactly ``{"catalog_id": str}``: the check is the
    activation's own (:func:`app.kernel.embeddings.provision
    .probe_catalog_entry` — the refusals, then load and embed one short
    text), the answer carries the entry's dimension, and nothing is stored.
    """

    model_config = ConfigDict(extra="forbid")

    catalog_id: str = Field(min_length=1)


class EmbeddingProfileUpdate(BaseModel):
    """What a patch may change: name, base URL, key, activity — nothing else.

    ``extra="allow"`` is deliberate: the service must see *which* extra the
    body carried to refuse it by name — a snapshot's hashed column gets the
    snapshot's sentence, any other unknown field its own 422 — where
    ``extra="forbid"`` would fold both into a generic validation error. An
    absent, empty or null ``api_key`` keeps the stored one (a non-empty
    string replaces it, endpoint profiles only); ``is_active`` flips,
    ``false`` refused with the document count while documents embed.
    """

    model_config = ConfigDict(extra="allow")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = None
    is_active: bool | None = None


class EmbeddingProfileRead(BaseModel):
    """A profile as every read shows it: the snapshot and its state.

    ``has_key`` names whether a key is stored (either tier) without ever
    carrying it; ``api_key_hint`` is the last four characters, the mask the
    row renders. ``embedded_documents`` is the grouped count of the user's
    documents that embed with this profile — the generation's size. The
    stamp pair answers null together until a first check ran (A6).
    """

    id: UUID
    name: str
    kind: str
    base_url: str | None
    model: str
    model_revision: str | None
    dimensions: int | None
    normalisation: str
    language_range: str
    batch_size: int | None
    is_active: bool
    license_accepted_at: datetime | None
    last_checked_at: datetime | None
    last_check_ok: bool | None
    embedded_documents: int
    has_key: bool
    api_key_hint: str | None


class EmbeddingTestResult(BaseModel):
    """What one connection test found: it ran, and it either answered or named why.

    ``dimension`` is the width the probe answered with — ``None`` when the
    probe failed before a vector came back. The stored profile's test writes
    the outcome as ``last_checked_at`` / ``last_check_ok`` in the same
    transaction; the by-value probe stores nothing.
    """

    ok: bool
    dimension: int | None
    latency_ms: int
    error: str | None


class EmbeddingActivationRequest(BaseModel):
    """The card's activation ask: an optional display name.

    The web sends the localised card name; the entry id is the service's
    fallback, so a bare activation still names its profile.
    """

    name: str | None = Field(default=None, max_length=120)


class EmbeddingActivationResult(BaseModel):
    """The activation's answer: the profile it created or reused, and the
    count of the user's documents outside the new generation — the face the
    section shows after the switch. No job rides it: the call never starts
    one (A3)."""

    profile: EmbeddingProfileRead
    stale_documents: int


def _probe_branch(value: object) -> str:
    """The union's discriminator: the presence of ``catalog_id`` decides.

    A carried, non-null ``catalog_id`` is the catalogue branch — the body's
    one field — and every other body is the endpoint form's, so the endpoint
    branch keeps its today shape untouched.
    """
    if isinstance(value, dict) and cast("dict[Any, Any]", value).get("catalog_id") is not None:
        return "catalog"
    return "endpoint"


EmbeddingProbeRequest = Annotated[
    Annotated[EmbeddingCatalogProbeRequest, Tag("catalog")]
    | Annotated[EmbeddingEndpointProbeRequest, Tag("endpoint")],
    Discriminator(_probe_branch),
]
"""The by-value probe request: the endpoint fields as today, or a catalogue
entry's id. The presence of ``catalog_id`` discriminates — the wizard's
"Verbindung prüfen" posts one or the other, and nothing is stored either
way."""
