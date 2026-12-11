"""First-run shapes: is the instance set up, and the one call that sets it up."""

from typing import Annotated, Any, Literal, cast
from uuid import UUID  # noqa: TC003  Pydantic resolves annotations at runtime

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

from app.kernel.contracts.models import (
    AI_ROLES,
    AUTHOR_TYPOLOGIES,
    CANON_STRICTNESS_MAX,
    CANON_STRICTNESS_MIN,
    DRAMATIC_FORM_MAX_LENGTH,
    WORD_GOAL_MAX,
    WORD_GOAL_MIN,
)
from app.kernel.interchange.demos import DEMO_SLUGS


class SetupStatus(BaseModel):
    complete: bool


class SetupErrorRead(BaseModel):
    """The setup refusals' wire body: ``HTTPException`` nests its sentence
    under ``detail`` — the already-complete 409 and the key-store 503 are
    this shape, never a bare string."""

    detail: str


class SetupNotReadyDetail(BaseModel):
    """The not-ready entry's facts: the sentence, the install state and one
    problem per missing file — the 409 names every gap, never a bare word."""

    detail: str
    state: str
    problems: list[str]


class SetupNotReadyRead(BaseModel):
    """The not-ready 409's wire body: the facts nested under ``detail``, as
    every ``HTTPException`` body is — beside the already-complete sentence
    the same status answers with."""

    detail: SetupNotReadyDetail


class SetupValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so the
    setup call's documented 422 union covers the field list its gate refusals
    answer with (the settings capability's validation-item pattern). The
    framework adds ``input`` (and ``ctx`` for value errors) to its items."""

    loc: list[str | int]
    msg: str
    type: str
    input: Any = None
    ctx: dict[str, Any] | None = None


class SetupValidationBody(BaseModel):
    """The field-list refusal's wire body: the gate's per-field refusals and
    the framework's own validation failures share this one shape."""

    detail: list[SetupValidationItem]


class SetupLicenseRefusal(BaseModel):
    """The licence refusal's facts: the sentence and the gated entry's licence
    id — the id names the acceptance the wizard's catalogue card must carry."""

    detail: str
    license_id: str


class SetupLicenseBody(BaseModel):
    """The licence refusal's wire body: the facts nested under ``detail``, as
    every ``HTTPException`` body is."""

    detail: SetupLicenseRefusal


class SetupJobLaneBusyDetail(BaseModel):
    """The installation lane's refusal facts: the code and the running job —
    the coded detail the wizard localizes (the settings and knowledge
    capabilities' own copies declare the same shape)."""

    code: Literal["job-lane-busy"]
    job_id: UUID


class SetupJobLaneBusyBody(BaseModel):
    """The busy-lane refusal's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: SetupJobLaneBusyDetail


class SetupRequest(BaseModel):
    novel_title: str = Field(min_length=1, max_length=200)
    # A demo slug imports that bundled archive instead of the blank novel.
    # A value outside the bundled slugs is refused as a 422 naming this field.
    demo: str | None = None
    # The wizard's per-novel answers, all optional. The vocabularies and
    # bounds are the kernel contract's shared constants (the Stitch drafts'
    # radio values) — writing's novel update validates against the same home;
    # ``dramatic_form`` stays a free string until the template wave pins its
    # vocabulary. A demo's own genre wins over ``genre`` (the service keeps
    # the archive's identity).
    genre: str | None = Field(default=None, max_length=80)
    # The ceiling is the Integer column's own (WORD_GOAL_MAX): a larger goal
    # is a 422 here, not an int32 overflow at the insert.
    target_words: int | None = Field(default=None, ge=WORD_GOAL_MIN, le=WORD_GOAL_MAX)
    author_typology: str | None = None
    dramatic_form: str | None = Field(default=None, max_length=DRAMATIC_FORM_MAX_LENGTH)
    ai_role: str | None = None
    canon_strictness: int | None = Field(
        default=None, ge=CANON_STRICTNESS_MIN, le=CANON_STRICTNESS_MAX
    )

    @field_validator("demo")
    @classmethod
    def demo_must_be_bundled(cls, value: str | None) -> str | None:
        if value is not None and value not in DEMO_SLUGS:
            raise ValueError(f"unknown demo: {value!r} is not one of the bundled demos")
        return value

    @field_validator("author_typology")
    @classmethod
    def _typology_is_in_the_vocabulary(cls, value: str | None) -> str | None:
        # A closed vocabulary in code, like PROVIDER_KINDS: a typo must fail
        # at the gate, naming this field, not land on the novel's row.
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

    connection: ConnectionRequest | None = None
    """The wizard's fifth step's answer: the models to provision. ``None``
    is the no-AI way, which must then say so through ``ai_disabled``."""
    ai_disabled: bool = False
    """The explicit exception: continue without AI. The model validator
    admits exactly one of the two ways forward."""

    @model_validator(mode="after")
    def _exactly_one_way_forward(self) -> SetupRequest:
        """Neither, or both, is a refusal naming the two fields.

        A connection provisions the models; ``ai_disabled`` continues
        without them. Carrying both is a contradiction — the flag would
        switch off what the connection just provisioned — and carrying
        neither leaves the instance's AI state unstated, which the wizard
        must never do.
        """
        ways = (self.connection is not None) + self.ai_disabled
        if ways != 1:
            raise ValueError(
                "exactly one of connection or ai_disabled is required:"
                " a connection provisions the models, ai_disabled continues without AI"
            )
        return self


class ConnectionLLM(BaseModel):
    """The connection's language-model half: the endpoint facts, the typed model.

    The model is typed, never discovered — no user exists to discover for.
    ``preset_id`` names the preset the form was filled from; the service
    uses its label for the display name when ``name`` is absent (Frage 3:
    never a raw preset id on the screen). ``api_key`` is write-only, like
    every key field; the column holds what the two-tier store returned.
    """

    preset_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: Literal["openai-chat", "anthropic"]
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str = ""
    models_url: str | None = Field(default=None, max_length=500)
    vendor: str | None = Field(default=None, max_length=40)
    model: str = Field(min_length=1, max_length=200)


class EmbeddingCatalogConnection(BaseModel):
    """The connection's catalogue branch: the entry's id, the optional name.

    The entry's acceptance rides its download's manifest (the download ask
    carried it), so the provisioning re-prove reads it from there — the
    connection carries no licence field of its own.
    """

    model_config = ConfigDict(extra="forbid")

    catalog_id: str = Field(min_length=1)
    name: str | None = Field(default=None, max_length=120)


class EmbeddingEndpointConnection(BaseModel):
    """The connection's endpoint branch: the form's fields, nothing discovered.

    ``dimensions`` is the optional truncation hint the endpoint may honour —
    the same field the settings create form carries.
    """

    name: str | None = Field(default=None, max_length=120)
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str = ""
    model: str = Field(min_length=1, max_length=200)
    dimensions: int | None = Field(default=None, gt=0)
    """The endpoint branch declares no ``catalog_id`` field: the union's
    discriminator reads the raw body, and a body without a non-null
    ``catalog_id`` is this branch — so no marker column reaches the
    generated client type."""


def _connection_branch(value: object) -> str:
    """The union's discriminator: the presence of ``catalog_id`` decides."""
    if isinstance(value, dict) and cast("dict[Any, Any]", value).get("catalog_id") is not None:
        return "catalog"
    return "endpoint"


ConnectionEmbedding = Annotated[
    Annotated[EmbeddingCatalogConnection, Tag("catalog")]
    | Annotated[EmbeddingEndpointConnection, Tag("endpoint")],
    Discriminator(_connection_branch),
]
"""The connection's embedding half: a catalogue entry's id, or an endpoint
by value — discriminated on the presence of ``catalog_id``, the style the
settings probe request established."""


class ConnectionRequest(BaseModel):
    """The wizard's connection: the language-model half and the embedding half."""

    llm: ConnectionLLM
    embedding: ConnectionEmbedding


class SetupResult(BaseModel):
    """The provisioning facts step 4 and the landing render.

    ``genre`` is the effective genre — the archive's own on the demo path,
    the passed genre on the blank path — and ``chapters`` the count the
    import/creation produced. The settings are nullable as the model is:
    a novel without an answer does not lie.
    """

    novel_id: UUID
    novel_title: str
    genre: str | None
    target_words: int | None
    author_typology: str | None
    dramatic_form: str | None
    ai_role: str | None
    canon_strictness: int | None
    chapters: int


class DownloadAsk(BaseModel):
    """The wizard's download ask: the licence acceptance, for gated entries."""

    accept_license: bool = False


class DownloadAccepted(BaseModel):
    """The 202's answer: the job the wizard polls for progress."""

    job_id: UUID


class DownloadJobRead(BaseModel):
    """What the wizard polls: the installation job's state, not its payload."""

    id: UUID
    kind: str
    status: str
    progress: int | None
    error: str | None
    result: dict[str, object] | None
