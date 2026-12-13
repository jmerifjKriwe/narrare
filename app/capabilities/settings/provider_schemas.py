"""Provider/model payloads, split out of schemas.py: providers,
models, presets and their probe/refusal bodies. schemas.py re-exports
them, so existing import paths stand.
"""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from typing import Literal
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, Field, field_validator

from app.kernel.configuration import fakes_allowed
from app.kernel.llm.models import PROVIDER_KINDS


class EmbeddingProbeRefusalBody(BaseModel):
    """The catalogue probe branch's refusal body: a failed catalogue check
    raises ``HTTPException(detail=<sentence>)``, so the wire carries the
    sentence as a string under ``detail`` — beside the endpoint branch's
    field list and the licence refusal's facts, one status, three bodies
    the union declares."""

    detail: str


class EmbeddingProbeLicenseRefusal(BaseModel):
    """The licence refusal's facts: the sentence and the gated entry's id —
    the id names the checkbox the catalogue card must tick."""

    detail: str
    license_id: str


class EmbeddingProbeLicenseBody(BaseModel):
    """The licence refusal's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: EmbeddingProbeLicenseRefusal


class ProviderHasModelsRefusal(BaseModel):
    """The provider delete guard's facts: the blocking models'
    identifiers beside the sentence."""

    code: Literal["provider-has-models"]
    detail: str
    models: list[str]


class ProviderHasModelsBody(BaseModel):
    """The provider delete guard's wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: ProviderHasModelsRefusal


class ProviderHasModelsBackstopDetail(BaseModel):
    """The FK backstop's guard facts: the same code and sentence, no
    models — the pointer the guard could not see names none."""

    code: Literal["provider-has-models"]
    detail: str


class ProviderHasModelsBackstopBody(BaseModel):
    """The FK backstop's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: ProviderHasModelsBackstopDetail


class DefaultProfileRefusal(BaseModel):
    """The default handover's lost race: the code and its sentence — the
    models face names the default family from the code alone."""

    code: Literal["default-profile"]
    detail: str


class DefaultProfileBody(BaseModel):
    """The default handover's wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: DefaultProfileRefusal


class ModelCreate(BaseModel):
    """One new model under one of the user's providers.

    The provider is named, not repeated: kind, endpoint and key live there.
    The service's gate refuses a ``provider_id`` that is not the user's —
    the schema cannot know ownership, only shape.
    """

    name: str = Field(min_length=1, max_length=120)
    provider_id: UUID
    model: str = Field(min_length=1, max_length=200)
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    request_timeout: float | None = Field(default=None, gt=0)


class ModelUpdate(BaseModel):
    """What a patch may change. The provider and the model string can move.

    Absent fields stay unchanged; present nulls clear the tunables. Clearing
    the name, the provider or the model string is refused by the service —
    a model without one of them is not a configuration. ``is_default: true``
    hands the default over from the current holder.
    """

    name: str | None = Field(default=None, min_length=1, max_length=120)
    provider_id: UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=200)
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    request_timeout: float | None = Field(default=None, gt=0)
    is_default: bool | None = None


class ModelRead(BaseModel):
    """A model as every read shows it: its provider named, no key anywhere.

    The key and its mask live on the provider; the model carries none. The
    four state fields are the settings row's marks, read-only facts:
    ``in_catalog`` is the resolution lookup's own answer (:func:`effective_info`
    with the provider's vendor — no second lookup path), and the
    ``last_error_*`` pair is the model's newest audit row, kept only when that
    call failed, so a later success clears the mark. ``catalog_max_output_tokens``
    is that same lookup's own output ceiling for the model string — beside,
    never merged into, the model's stored ``max_output_tokens``, whose column
    keeps its own meaning (the one ceiling a custom choice is bounded by).
    """

    id: UUID
    name: str
    provider_id: UUID
    provider_name: str
    model: str
    is_default: bool
    context_window: int | None
    max_output_tokens: int | None
    catalog_max_output_tokens: int | None
    temperature: float | None
    request_timeout: float | None
    in_catalog: bool
    last_error_code: str | None
    last_error_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ProviderCreate(BaseModel):
    """One new provider: the saved endpoint its models hang off.

    ``api_key`` is write-only; the mask comes back.
    """

    name: str = Field(min_length=1, max_length=120)
    kind: str
    base_url: str | None = Field(default=None, max_length=500)
    models_url: str | None = Field(default=None, max_length=500)
    vendor: str | None = Field(default=None, max_length=40)
    api_key: str | None = None

    @field_validator("kind")
    @classmethod
    def _kind_is_in_the_vocabulary(cls, value: str) -> str:
        return _kind_in_the_provider_vocabulary(value)


class ProviderProbeRequest(BaseModel):
    """The by-value probe: the endpoint facts the form holds, nothing stored.

    The wizard's "Verbindung prüfen" posts this before anything is saved —
    the gate's refusals are the create's 422s, a carried key with no place
    to be stored is the probe problem naming the remedy (not a 503), and the
    endpoint's own answer is the outcome. ``name`` rides along for the
    provisioning step's later display; the probe itself never stores.
    """

    name: str | None = Field(default=None, max_length=120)
    kind: str
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = None
    model: str = Field(min_length=1, max_length=200)

    @field_validator("kind")
    @classmethod
    def _kind_is_in_the_vocabulary(cls, value: str) -> str:
        return _kind_in_the_provider_vocabulary(value)


class ProviderProbeResult(BaseModel):
    """What one connection probe found: it ran, and it either answered or named why."""

    ok: bool
    latency_ms: int
    error: str | None


class ProviderUpdate(BaseModel):
    """What a patch may change. The kind is what the provider is: not editable.

    Absent fields stay unchanged; present nulls clear the nullable columns.
    """

    name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)
    models_url: str | None = Field(default=None, max_length=500)
    vendor: str | None = Field(default=None, max_length=40)
    api_key: str | None = None


class ProviderRead(BaseModel):
    """A provider as every read shows it: the mask, never the key."""

    id: UUID
    name: str
    kind: str
    base_url: str | None
    models_url: str | None
    vendor: str | None
    api_key_mask: str | None


class ProviderCreated(ProviderRead):
    """The create's answer: the one response that carries the full key.

    ``api_key`` is the plaintext exactly once, for the client that just sent
    it to confirm against; it is ``None`` when no key was stored (a fake, or
    a local endpoint without one).
    """

    api_key: str | None = None


class PresetRead(BaseModel):
    """One provider preset as the create form reads it, with the catalog join.

    The preset is the kernel table's row — label, model and vendor are the
    vendors' proper spellings, data rather than catalog text. ``models`` is
    the vendor's catalog vocabulary, bare and sorted, the model picker's
    list; a vendor the catalog does not carry joins to an empty list and the
    form still saves free text. ``snapshot_date`` is the catalog's own date,
    ``None`` when the snapshot names none — the picker's honesty mark rides
    this response, so the form needs no second call.
    """

    id: str
    label: str
    kind: str
    base_url: str
    models_url: str | None
    vendor: str
    model: str
    note_key: str | None
    models: list[str]
    snapshot_date: str | None


class ModelTestResult(BaseModel):
    """What one connection test found: it ran, and it either answered or named why."""

    ok: bool
    error: str | None
    latency_ms: int


def _kind_in_the_provider_vocabulary(value: str) -> str:
    """The provider-kind gate every request schema shares.

    A closed vocabulary in code, like ENTITY_TYPES; a typo must fail at the
    gate, not at the first call that resolves the provider. A fake is a
    development tool, not a provider kind for users: without the switch it is
    refused here, where every create and probe passes.
    """
    if value == "fake" and not fakes_allowed():
        raise ValueError(
            "provider kind 'fake' is a development tool; set NARRE_ALLOW_FAKE=1 to use it"
        )
    if value not in PROVIDER_KINDS:
        known = "|".join(PROVIDER_KINDS)
        raise ValueError(f"unknown provider kind {value!r}; known: {known}")
    return value
