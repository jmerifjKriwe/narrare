"""Shared refusal shapes: the machine-readable detail the surfaces localize.

The wire's failures carry ``{"detail": {"code": …, "detail": …}}`` — a code
the UI names in its own words and a sentence for the log and the curious.
The kernel owns the shape and the one closed list of codes; every router
raises its own ``HTTPException`` with it, so the kernel imports no web
framework.
"""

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


class NotConfiguredError(Exception):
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


CLEARTEXT_REFUSAL_TYPE = "value_error.cleartext_refused"
"""The 422 field-detail ``type`` a cleartext scheme refusal carries.

The field lists the provision gates raise keep their shape — ``loc``,
``msg`` and ``type`` — so no client needs a new schema, while a consumer can
tell the cleartext refusal from every other field refusal without rendering
the wire's English sentence; the ``msg`` stays the explaining sentence for
API users. One constant, two gates (the language-model and the embedding
endpoint): the string is defined once, here beside the wire vocabulary."""
