"""Shared refusal shapes: the machine-readable detail the surfaces localize.

The wire's failures carry ``{"detail": {"code": …, "detail": …}}`` — a code
the UI names in its own words and a sentence for the log and the curious.
The kernel owns the error base classes (``DomainError``/``CodedError``),
the wire-shape builders and the one closed list of codes, and imports no
web framework: ``app/api/error_handlers.py`` turns any ``DomainError``
into a ``JSONResponse``.
"""

from collections.abc import Callable, Sequence  # noqa: TC003
from enum import StrEnum


class ErrorCode(StrEnum):
    """Every code a failure can carry, in one list both trees read.

    The generator writes these members to ``web/lib/generated/errorCodes.ts``,
    so the backend's refusals and the web's exhaustive mapping cannot name
    different vocabularies. A member's value is the wire's own string and
    serializes as itself.
    """

    AI_DISABLED = "ai-disabled"
    ARCHIVE_INVALID = "archive_invalid"
    BUDGET_REFUSED = "budget-refused"
    DEFAULT_PROFILE = "default-profile"
    DOCUMENT_EMPTY = "document-empty"
    EMBEDDING_MISMATCH = "embedding-mismatch"
    EMBEDDING_NOT_CONFIGURED = "embedding-not-configured"
    ENTITY_INVALID = "entity-invalid"
    ENTITY_TYPE_REQUIRED = "entity-type-required"
    ENTITY_TYPE_UNKNOWN = "entity-type-unknown"
    EXTRACTION_FAILED = "extraction-failed"
    HUNK_ALREADY_DECIDED = "hunk_already_decided"
    JOB_LANE_BUSY = "job-lane-busy"
    KEY_UNAVAILABLE = "key-unavailable"
    LLM_NOT_CONFIGURED = "llm-not-configured"
    MODE_UNKNOWN = "mode-unknown"
    MODEL_NOT_FOUND = "model-not-found"
    NO_CONTEXT = "no-context"
    NOT_FOUND = "not-found"
    ORDER_MISMATCH = "order_mismatch"
    OUTPUT_PROFILE = "output-profile"
    PROMPT_REFUSED = "prompt-refused"
    PROPOSAL_STALE = "proposal-stale"
    PROVIDER_AUTH = "provider-auth"
    PROVIDER_ERROR = "provider-error"
    PROVIDER_HAS_MODELS = "provider-has-models"
    PROVIDER_UNAVAILABLE = "provider-unavailable"
    RATE_LIMITED = "rate-limited"
    RELATION_DUPLICATE = "relation-duplicate"
    RELATION_LIMIT = "relation-limit"
    RELATION_TARGET_INVALID = "relation-target-invalid"
    SCENE_CONFLICT = "scene_conflict"
    SESSION_CLOSED = "session-closed"
    SUGGESTION_MISMATCH = "suggestion-mismatch"
    TARGET_NOT_EMPTY = "target_not_empty"
    UNKNOWN = "unknown"


class SafeError:
    """Marker mixin: the exception's message is our own safe text, never raw foreign text."""


class SafeRuntimeError(SafeError, RuntimeError):
    """A RuntimeError whose fixed sentence is safe to show, store and log."""


def safe_error_text(failure: BaseException, *, fallback: str = "") -> str:
    """The failure's own sentence when it is marked safe, else ``fallback``."""
    if isinstance(failure, SafeError):
        return str(failure)
    return fallback


class DomainError(SafeError, Exception):
    """Base class for domain failures that map directly to an HTTP response.

    Subclasses declare ``status`` as an int class attribute (or override it as
    a property when the status depends on instance state, e.g. 404 vs. 422).
    """

    status: int = 500  # concrete subclasses must declare an explicit 4xx/5xx status

    @property
    def headers(self) -> dict[str, str] | None:
        return None

    def response_detail(self) -> object:
        return str(self)

    def response_body(self) -> dict[str, object]:
        return {"detail": self.response_detail()}


class CodedError(DomainError):
    """A DomainError whose wire detail carries a closed ErrorCode."""

    code: ErrorCode

    def payload(self) -> dict[str, object]:
        detail = str(self)
        if detail:
            return coded_detail(self.code, detail)
        return coded(self.code)

    def response_detail(self) -> dict[str, object]:
        return self.payload()


class NotConfiguredError(CodedError):
    """No provider serves this task's surface: the missing model, by name.

    ``code`` is the wire code the surface answers with —
    :attr:`ErrorCode.LLM_NOT_CONFIGURED` when no language model serves the
    task, :attr:`ErrorCode.EMBEDDING_NOT_CONFIGURED` when no embedding model
    serves retrieval, :attr:`ErrorCode.AI_DISABLED` when the user's own
    switch stands — a choice, not an absence. ``detail`` names the cause
    when one exists — the model file's name — and the exception text is
    ``detail or str(code)``, so ``str(error)`` carries the file name as well
    as the 409 payload does; a job lane that records the handler's failure
    still carries the name it renders, not a traceback sentence.
    """

    status = 409

    def __init__(self, code: ErrorCode, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or str(code))

    def payload(self) -> dict[str, object]:
        """The wire's refusal detail: the code with its sentence, or the code alone."""
        if self.detail:
            return coded_detail(self.code, self.detail)
        return coded(self.code)


def coded(code: ErrorCode, **facts: object) -> dict[str, object]:
    """A refusal that carries its own facts instead of a sentence.

    The code stays first — the key order the wire has always had — and each
    fact follows in the caller's order, so a dict built here serializes exactly
    as the inline one it replaces.
    """
    return {"code": code, **facts}


def coded_detail(
    code: ErrorCode,
    detail: str = "",
    *,
    row: int | None = None,
    field: str | None = None,
    **facts: object,
) -> dict[str, object]:
    """The refusal's detail: the code the surfaces localize, its sentence,
    then the optional structure the surface reads or marks instead of
    printing — ``row`` for a relation line's index in the sent list, ``field``
    for an entity field's name, and any further fact as a sibling key in the
    caller's order. Absent structure adds no key."""
    payload: dict[str, object] = {"code": code, "detail": detail}
    if row is not None:
        payload["row"] = row
    if field is not None:
        payload["field"] = field
    payload.update(facts)
    return payload


def field_refusal_detail(
    fields: Sequence[str],
    message_for: Callable[[str], str],
    type_for: Callable[[str], str] | None = None,
) -> list[dict[str, object]]:
    """Build the FastAPI-shaped 422 field-error list shared by refusal errors."""
    return [
        {
            "loc": ["body", field],
            "msg": message_for(field),
            "type": type_for(field) if type_for is not None else "value_error",
        }
        for field in fields
    ]


CLEARTEXT_REFUSAL_TYPE = "value_error.cleartext_refused"
"""The 422 field-detail ``type`` a cleartext scheme refusal carries.

The field lists the provision gates raise keep their shape — ``loc``,
``msg`` and ``type`` — so no client needs a new schema, while a consumer can
tell the cleartext refusal from every other field refusal without rendering
the wire's English sentence; the ``msg`` stays the explaining sentence for
API users. One constant, two gates (the language-model and the embedding
endpoint): the string is defined once, here beside the wire vocabulary."""


class FieldRefusalError(DomainError, ValueError):
    """A provision gate refuses a configuration; ``fields`` names the columns.

    ``field_messages`` names a field's own reason when the shared sentence
    would be wrong for it — a present, syntactically valid ``base_url``
    refused for its scheme is not "missing or unusable". ``cleartext_fields``
    marks the fields whose refusal is the cleartext scheme rule, carried as
    the machine-readable detail type. Both provisioning gates (language-model
    and embedding endpoint) raise this shape as their own named subclass.
    """

    status = 422

    def __init__(
        self,
        fields: tuple[str, ...],
        message: str,
        *,
        field_messages: dict[str, str] | None = None,
        cleartext_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.fields = fields
        self.field_messages = field_messages or {}
        self.cleartext_fields = cleartext_fields

    def message_for(self, field: str) -> str:
        """The refusal to show for one field; the shared sentence when it has none."""
        return self.field_messages.get(field, str(self))

    def type_for(self, field: str) -> str:
        """The 422 detail type for one field; the cleartext rule has its own."""
        return CLEARTEXT_REFUSAL_TYPE if field in self.cleartext_fields else "value_error"

    def response_detail(self) -> list[dict[str, object]]:
        return field_refusal_detail(self.fields, self.message_for, self.type_for)
