"""Embedding profile errors, split out of embedding_service.py: the coded
and domain refusals the router translates. embedding_service.py
re-exports them, so existing import paths stand.
"""

from sqlalchemy.exc import DBAPIError

from app.kernel.db.sqlstate import UNIQUE_VIOLATION
from app.kernel.errors import DomainError

DEADLOCK_DETECTED = "40P01"
"""PostgreSQL's deadlock-detected SQLSTATE."""


def _sqlstate(error: BaseException) -> str | None:
    """The driver's SQLSTATE, read through SQLAlchemy's asyncpg wrapper."""
    orig = getattr(error, "orig", None)
    for candidate in (orig, getattr(orig, "__cause__", None), error):
        if candidate is None:
            continue
        for attribute in ("sqlstate", "pgcode"):
            value = getattr(candidate, attribute, None)
            if isinstance(value, str):
                return value
    return None


def is_embedding_activation_conflict(error: BaseException) -> bool:
    """Whether a failed activation write lost a race, not the database.

    Two concurrent flips deadlock on the old-false bulk update (40P01), or a
    newly inserted profile racing the flip trips the one-active partial
    unique index (23505). Every other database failure stays unhandled.
    """
    if not isinstance(error, DBAPIError):
        return False
    # SQLAlchemy 2.1 wraps asyncpg's DeadlockDetectedError (an unmapped
    # PostgresError) in its base DBAPIError, while a unique violation is an
    # IntegrityError; the SQLSTATE is the stable classification either way.
    return _sqlstate(error) in {UNIQUE_VIOLATION, DEADLOCK_DETECTED}


class EmbeddingProfileNotFoundError(DomainError, LookupError):
    """No embedding profile of the user's carries the id.

    The wire sentence is the canonical ``profile not found``; the raised
    message keeps the id for the log.
    """

    status = 404

    def response_detail(self) -> str:
        return "profile not found"


class EmbeddingSnapshotRefusedError(DomainError, ValueError):
    """A hashed column in a patch body; ``field`` names it.

    The snapshot's own refusal, not a field-list one: exactly one column was
    attacked, and the answer names it alone so the row's note can quote the
    rule — a profile is a snapshot, the changed model is a new profile.
    """

    status = 422

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field

    def response_detail(self) -> dict[str, object]:
        return {"detail": str(self), "field": self.field}


class EmbeddingProfileInUseError(DomainError, RuntimeError):
    """Documents still embed with this profile; ``count`` names how many.

    ``count`` is ``None`` on the FK backstop's answer, which names no
    count the guard could not see; the payload then omits it.
    """

    status = 409

    def __init__(
        self,
        count: int | None = None,
        message: str = "the profile still embeds documents (the database refused the delete)",
    ) -> None:
        super().__init__(message)
        self.count = count

    def response_detail(self) -> dict[str, object]:
        detail: dict[str, object] = {"detail": str(self)}
        if self.count is not None:
            detail["count"] = self.count
        return detail


class EmbeddingProfileActiveError(DomainError, RuntimeError):
    """The profile is active: activate another profile before this write."""

    status = 409


class EmbeddingActivationConflictError(DomainError, RuntimeError):
    """Another activation won the race; reload and retry the flip."""

    status = 409
