"""The settings payloads: the language, the theme, the profile, the
providers, the models, the assignments.

``None`` on the locale means "follow the browser"; on the author name it
falls back to the email label, and on the daily goal it means no goal. On a
provider update, an ``api_key`` that is absent or empty means "keep the
stored one" — clearing a key is not an operation, only replacing it is.
The atelier's four wizard defaults (#905) ride the same user row and the
same partial rule: absent keeps the stored answer, a carried ``null``
clears it.
Every read of a provider shows the mask (``sk-…`` plus the last four
characters), never the key: the one response that carries the full key is
the provider create's, once (design §Masked keys). A model carries no key at
all — it names a provider, and the provider holds the secret.
"""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from typing import Annotated, Any, Literal, Self, cast
from uuid import UUID  # noqa: TC003

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

from app.generated.locales import LOCALES
from app.kernel.configuration import fakes_allowed
from app.kernel.contracts.models import (
    AI_ROLES,
    AUTHOR_TYPOLOGIES,
    CANON_STRICTNESS_MAX,
    CANON_STRICTNESS_MIN,
    DRAMATIC_FORM_MAX_LENGTH,
    WORD_GOAL_MAX,
    WORD_GOAL_MIN,
)
from app.kernel.language_tag import LANGUAGE_TAG_MAX_LENGTH
from app.kernel.llm.models import (
    CUSTOM_OUTPUT_PROFILE,
    OUTPUT_PROFILE_CUSTOM_MAX,
    OUTPUT_PROFILES,
    PROVIDER_KINDS,
)
from app.kernel.llm.resolution import OutputProfile
from app.kernel.updates.constants import (
    UPDATE_CHECK_INTERVAL_DEFAULT,
    UPDATE_CHECK_INTERVAL_MAX,
    UPDATE_CHECK_INTERVAL_MIN,
)


class SettingsRead(BaseModel):
    locale: str | None
    theme: str | None
    # The profile's answers (W4 D9/D22, D8): the user block's label and the
    # atelier's daily goal. None is the honest unset — the email label and
    # no goal — never a guessed value.
    author_name: str | None
    daily_goal_words: int | None
    # The update check's interval (design 2026-11-24): the user's answer, seven
    # days by default. None only when the instance is uninstalled — an installed
    # row always carries the product default.
    update_check_interval_days: int | None
    # The row's own email (W4 Task 10): the user block's fallback label when
    # no author name is stored. Read-only — the preference write carries no
    # email; the local instance's row may hold none, and None is the honest
    # answer then.
    email: str | None
    # The atelier's four wizard defaults (#905): user scope, the explicit
    # source a new book inherits from. None is the honest unset — an
    # unanswered atelier does not lie, and the new-book dialog falls back to
    # its own neutral. The read is straight off the row, never a default.
    author_typology: str | None
    dramatic_form: str | None
    ai_role: str | None
    canon_strictness: int | None
    # The user's own AI switch (PR 3a): True while the user has switched AI
    # off, False while AI may answer. None only when the instance is
    # uninstalled — an installed row always carries the switch's answer
    # (the server default False), the same D14 shape the update interval
    # reads with.
    ai_disabled: bool | None


class SettingsErrorRead(BaseModel):
    """The settings write's refusal body: ``HTTPException`` nests its
    sentence under ``detail`` — the pre-setup 409 is this shape, never a
    bare string or a field list."""

    detail: str


class SettingsValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so the
    embedding probe's documented 422 union covers both bodies the route
    answers with (the prompts capability's ``ValidationItem`` pattern). The
    framework adds ``input`` (and ``ctx`` for value errors) to its items."""

    loc: list[str | int]
    msg: str
    type: str
    input: Any = None
    ctx: dict[str, Any] | None = None


class SettingsValidationBody(BaseModel):
    """The framework's own 422 body, mirrored for the probe's union."""

    detail: list[SettingsValidationItem]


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


class JobLaneBusyDetail(BaseModel):
    """The download lane's refusal facts: the code and the running job —
    the coded detail the surfaces localize (the knowledge capability's
    own copy declares the re-embed door's same shape)."""

    code: Literal["job-lane-busy"]
    job_id: UUID


class JobLaneBusyBody(BaseModel):
    """The download lane's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: JobLaneBusyDetail


class KeyUnavailableDetail(BaseModel):
    """The lost-key facts: the code and the sentence naming the row
    whose key its tier cannot produce."""

    code: Literal["key-unavailable"]
    detail: str


class KeyUnavailableBody(BaseModel):
    """The lost-key wire body: the facts nested under ``detail``, as
    every ``HTTPException`` body is."""

    detail: KeyUnavailableDetail


class SettingsUpdate(BaseModel):
    # Partial like every sibling field: an absent locale keeps the stored
    # answer — the AI switch carries the flag alone, so another tab's language
    # write is never reverted — while a carried ``null`` hands the choice back
    # to the browser. ``{}`` names no field at all and is a client bug, not a
    # silent no-op: the validator below refuses it. The width is the column's
    # own (String(LANGUAGE_TAG_MAX_LENGTH)) — the registry's longest code.
    locale: str | None = Field(default=None, max_length=LANGUAGE_TAG_MAX_LENGTH)
    # The profile fields (W4) are present-and-nullable through
    # ``model_fields_set``, the novel update's rule: an absent field keeps the
    # stored answer — the language switchers carry the locale alone — while a
    # carried ``null`` clears it, the author name back to the email label and
    # the daily goal back to no goal. Absent and null are different answers.
    author_name: str | None = None
    # A goal counts from one; the ceiling is the Integer column's own
    # (WORD_GOAL_MAX), a 422 here rather than an overflow at the write.
    daily_goal_words: int | None = Field(default=None, ge=WORD_GOAL_MIN, le=WORD_GOAL_MAX)
    # The update check's interval, partial like the profile fields: absent keeps
    # the stored answer, a carried ``None`` resets to the kernel's product
    # default. The bounds are the kernel constants' own.
    update_check_interval_days: int | None = Field(
        default=None,
        ge=UPDATE_CHECK_INTERVAL_MIN,
        le=UPDATE_CHECK_INTERVAL_MAX,
        # A carried null resets to this value. The key is deliberately not
        # OpenAPI's ``default``: the field's default is ``None`` ("absent, no
        # change"), while this names the value a carried null writes.
        # ``UpdatesSection.contract.test.ts`` is the consumer.
        json_schema_extra={"x-narrare-null-reset": UPDATE_CHECK_INTERVAL_DEFAULT},
    )
    # The atelier's four wizard defaults (#905), partial like the profile
    # fields: an absent field keeps the stored answer, a carried ``null``
    # clears it back to the honest unset. The vocabularies and bounds are the
    # kernel contract's shared constants — the same home setup's request and
    # writing's novel update validate against. ``dramatic_form`` stays a free
    # string until the template wave pins its vocabulary; its width is the
    # column's own.
    author_typology: str | None = None
    dramatic_form: str | None = Field(default=None, max_length=DRAMATIC_FORM_MAX_LENGTH)
    ai_role: str | None = None
    canon_strictness: int | None = Field(
        default=None, ge=CANON_STRICTNESS_MIN, le=CANON_STRICTNESS_MAX
    )
    # The user's own AI switch (PR 3a), partial like the profile fields: an
    # absent field keeps the stored answer, a carried ``true`` or ``false``
    # sets it. A carried ``null`` is refused (the validator below) — the
    # flag is a boolean, and a switch has no third state to clear into;
    # ``false`` is the honest off.
    ai_disabled: bool | None = None

    @field_validator("ai_disabled")
    @classmethod
    def _a_carried_null_is_no_answer(cls, value: bool | None) -> bool | None:
        # The switch is a boolean, carried or absent. ``locale`` is nullable
        # because "no opinion" hands the choice to the browser; the AI switch
        # has no such third state — a carried ``null`` would silently read as
        # "keep", and the carried-null rule says refuse, never guess.
        if value is None:
            raise ValueError("ai_disabled is a boolean: carry true or false, or omit the field")
        return value

    @field_validator("locale")
    @classmethod
    def _carried_by_the_catalog(cls, value: str | None) -> str | None:
        # The registry's entries are the list of languages; a code outside it
        # would render an untranslated page and hide the mistake.
        if value is not None and value not in LOCALES:
            known = ", ".join(LOCALES)
            raise ValueError(f"unknown locale {value!r}; the catalog carries {known}")
        return value

    @field_validator("author_name")
    @classmethod
    def _trimmed_and_bounded(cls, value: str | None) -> str | None:
        # The user block's label, trimmed like the novel's author:
        # whitespace-only is the honest unset (the email label answers),
        # and the width is the column's own (String(200)).
        name = (value or "").strip() or None
        if name is not None and len(name) > 200:
            raise ValueError("author_name is at most 200 characters")
        return name

    @field_validator("dramatic_form", mode="before")
    @classmethod
    def _blank_dramatic_form_is_unset(cls, value: str | None) -> str | None:
        # The column keeps dramatic_form a free string, but a blank answer is
        # the honest unset, never a phantom option in the select: "" and
        # whitespace-only fold to the carried null before the width check runs.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("author_typology")
    @classmethod
    def _typology_is_in_the_vocabulary(cls, value: str | None) -> str | None:
        # A closed vocabulary in code, like the setup request's own check: a
        # typo must fail at the gate, naming this field, not land on the row.
        if value is not None and value not in AUTHOR_TYPOLOGIES:
            known = "|".join(AUTHOR_TYPOLOGIES)
            raise ValueError(f"unknown author_typology {value!r}; known: {known}")
        return value

    @field_validator("ai_role")
    @classmethod
    def _role_is_in_the_vocabulary(cls, value: str | None) -> str | None:
        if value is not None and value not in AI_ROLES:
            known = "|".join(AI_ROLES)
            raise ValueError(f"unknown ai_role {value!r}; known: {known}")
        return value

    @model_validator(mode="after")
    def _an_empty_body_is_a_client_bug(self) -> Self:
        """``{}`` names no field, so it names no change: refused, never a
        silent no-op (and never "clear everything")."""
        if not self.model_fields_set:
            raise ValueError("the settings patch names no field")
        return self


THEMES: tuple[str, ...] = ("light", "dark")


class SettingsThemeRead(BaseModel):
    theme: str | None


class SettingsThemeUpdate(BaseModel):
    # Present and nullable for the same reason as the locale: ``{"theme": null}``
    # hands the choice back to the system, while ``{}`` is a client bug.
    theme: str | None

    @field_validator("theme")
    @classmethod
    def _one_of_the_two(cls, value: str | None) -> str | None:
        if value is not None and value not in THEMES:
            known = ", ".join(THEMES)
            raise ValueError(f"unknown theme {value!r}; the app carries {known}")
        return value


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


class AssignmentUpdate(BaseModel):
    """``profile_id: null`` clears the task's assignment (back down the cascade).

    ``output_profile`` is the task's output-length choice (W8): a vocabulary
    name (:data:`OUTPUT_PROFILES`) or an explicit number — the number *is*
    the custom profile's carrier, there is no ``"custom"`` string. Absent
    and carried null both mean ``balanced``: the profile column has no
    two-state semantics, so a save that omits the field states ``balanced``
    by that fact. A custom number above the assigned model's stored
    ``max_output_tokens`` is refused by the service's gate (422 naming the
    field). With no stored ceiling the catalog's own output limit is the
    ceiling: a custom number or a named constant above it is refused the same
    way, naming that limit; with neither known nothing bounds the choice.
    """

    profile_id: UUID | None
    output_profile: str | int | None = None

    @field_validator("output_profile", mode="before")
    @classmethod
    def _a_name_of_the_vocabulary_or_an_explicit_number(cls, value: object) -> object:
        # Before the union's coercion: a bool would otherwise arrive as 1 and
        # pass for the custom number 1 — a truth value is no token count.
        if value is None:
            return None
        if isinstance(value, str):
            # A str must name the vocabulary; "custom" is not a name — the
            # number itself rides instead.
            if value == CUSTOM_OUTPUT_PROFILE:
                raise ValueError("the custom output profile rides as its number, not as a name")
            if value not in OUTPUT_PROFILES:
                known = ", ".join(OUTPUT_PROFILES)
                raise ValueError(
                    f"unknown output profile {value!r}; known: {known},"
                    " or a custom token count as a number"
                )
            return value
        if isinstance(value, bool):
            raise ValueError("a token count is a whole number, not a flag")
        if isinstance(value, int):
            if not (1 <= value <= OUTPUT_PROFILE_CUSTOM_MAX):
                raise ValueError(
                    "a custom output profile is a token count between 1 and"
                    f" {OUTPUT_PROFILE_CUSTOM_MAX}"
                )
            return value
        raise ValueError(
            "an output profile is a vocabulary name or a custom token count as a number"
        )

    def output_choice(self) -> OutputProfile | None:
        """The carried choice as the kernel's type; ``None`` means no choice."""
        if self.output_profile is None:
            return None
        if isinstance(self.output_profile, int):
            return OutputProfile(name=CUSTOM_OUTPUT_PROFILE, custom=self.output_profile)
        return OutputProfile(name=self.output_profile)


class AssignmentRead(BaseModel):
    """A stored assignment as every read shows it: the model and the profile.

    The profile fields mirror the row's columns — ``custom`` beside its
    number, the vocabulary's default where no choice was stored.
    """

    task_key: str
    profile_id: UUID | None
    output_profile: str
    output_profile_custom: int | None


class AssignmentFieldRefusalRead(BaseModel):
    """One refused field inside the assignment PUT's field-list 422."""

    loc: list[str]
    msg: str
    type: str


class OutputProfileRefusalRead(BaseModel):
    """The assignment PUT's 422 when the output choice missed a known limit.

    The coded detail the task editor's face reads: the field and the ceiling
    the service compared, so the face names the refusing number instead of
    deriving a second one from the model row.
    """

    code: Literal["output-profile"]
    detail: str
    field: Literal["output_profile"]
    limit: int


class AssignmentRefusalsRead(BaseModel):
    """The assignment PUT's 422 body: a refused field list, or the coded
    output-profile conflict naming its limit."""

    detail: list[AssignmentFieldRefusalRead] | OutputProfileRefusalRead


class TaskEffectiveRead(BaseModel):
    """One known task key and the tier that actually serves it.

    ``profile_id`` and ``profile_name`` are ``None`` exactly when no model
    serves — the environment tier answers, or nothing does. ``kind`` names
    the serving adapter either way (``fake``, ``openai-chat`` or
    ``anthropic``), so the page can say what answers without claiming the
    cascade's stored choice. ``none`` is the honest absence: no tier serves,
    the model fields are ``None`` and the row reserves nothing. An
    audit-only key has no serving tier: ``kind`` is ``audit``, the model
    fields are ``None``, and ``assignable`` is ``False``.

    The output profile is the honesty seam (W8): ``output_profile`` names the
    choice the serving assignment carried (``balanced`` when none did) and
    ``resolved_output_tokens`` is the number a call reserves — the target,
    ``min``-ed with the model's stored ``max_output_tokens`` where one is
    stored, the target itself where none is (an unknown ceiling is never
    invented). An audit-only key names no profile and reserves nothing:
    both fields are ``None`` there.
    """

    task_key: str
    profile_id: UUID | None
    profile_name: str | None
    kind: str
    assignable: bool
    output_profile: str | None
    resolved_output_tokens: int | None


class DriverRead(BaseModel):
    """The instance's driver kind as one word: what actually answers.

    ``unconfigured`` while no assignable task is served; ``fake`` while every
    serving tier is the local fake adapter — the cascade's floor or a stored
    fake row; ``configured`` once any provider adapter serves one;
    ``disabled`` while the user's own AI switch stands — the row read before
    the cascade, because what may answer shadows every tier's word.
    ``fakeAllowed`` carries the development switch's own answer, so no face
    has to guess whether a fake is a development choice or an absence. The
    offline card claims a local driver only on ``fake``, and a stored fake
    row without the switch reads ``unconfigured``. The read is the tasks
    read's own resolution reduced to this word, never a second derivation,
    so it can never disagree with the task list's rows — and it fails as the
    tasks read fails: a provider whose key its tier can no longer produce is
    the 502 the router maps.
    """

    kind: Literal["fake", "configured", "unconfigured", "disabled"]
    fakeAllowed: bool  # noqa: N815 — the wire names this field in camelCase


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
