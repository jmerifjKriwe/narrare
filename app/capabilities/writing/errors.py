"""Writing's domain errors, split out of the service module: the coded
and domain refusals the routers translate and the tests import. The
service module re-exports them, so existing import paths stand.
"""

from typing import Literal
from uuid import UUID  # noqa: TC003

from app.capabilities.writing.schemas import SceneRead  # noqa: TC001
from app.kernel.errors import CodedError, DomainError, ErrorCode, coded, field_refusal_detail


class NotFoundError(DomainError):
    """The row does not exist or belongs to another user; the two are one answer.

    The message is the resource sentence the surface answers — ``novel not
    found``, ``chapter not found``, ``scene not found``; the default keeps a
    bare raise honest.
    """

    status = 404

    def __init__(self, message: str = "not found") -> None:
        super().__init__(message)


class PassageNotFoundError(NotFoundError):
    """The chunk (on attach) or the link (on detach) does not exist, belongs
    to another user, or — on detach — to another scene: the scoped absence
    the router answers as ``passage not found``, distinct from the scene's
    own ``scene not found``."""

    def __init__(self, message: str = "passage not found") -> None:
        super().__init__(message)


class PassageAlreadyAttachedError(DomainError):
    """This chunk is already attached to this scene — the named 409."""

    status = 409

    def __init__(self, message: str = "this passage is already attached to this scene") -> None:
        super().__init__(message)


class TargetNotEmptyError(CodedError):
    """The export target exists and is non-empty; `path` names it."""

    status = 409
    code = ErrorCode.TARGET_NOT_EMPTY

    def __init__(self, path: str) -> None:
        super().__init__(f"target not empty: {path}")
        self.path = path

    def payload(self) -> dict[str, object]:
        return coded(self.code, path=self.path)


class OrderMismatchError(CodedError):
    """The body is not the parent's current whole of ids — a novel's chapters
    or a chapter's scenes; `current` is, in position order — the arrangement
    the client reverts to."""

    status = 409
    code = ErrorCode.ORDER_MISMATCH

    def __init__(self, current: list[UUID], *, key: Literal["chapter_ids", "scene_ids"]) -> None:
        super().__init__("order mismatch")
        self.current = current
        self.key = key

    def payload(self) -> dict[str, object]:
        return coded(self.code, **{self.key: [str(i) for i in self.current]})


class SceneConflictError(CodedError):
    """A body write carried a stale stamp — another writer saved first.
    ``current`` is the stored scene, the truth the refused writer's surface
    shows so the conflict can be named instead of the words silently lost."""

    status = 409
    code = ErrorCode.SCENE_CONFLICT

    def __init__(self, current: SceneRead) -> None:
        super().__init__("scene conflict")
        self.current = current

    def payload(self) -> dict[str, object]:
        return coded(self.code, scene=self.current.model_dump(mode="json"))


class ProposalStaleError(CodedError):
    """An accept arrived after the scene moved under its proposal.

    The proposal's stored stamp no longer equals the scene's — an edit the
    proposal did not make landed first. The service records the proposal
    ``stale`` in its own commit before raising, writes no scene text, and
    carries the stored scene here so the surface can show the prose the
    proposal raced. Accept stays refused on a stale proposal; discard
    remains allowed (design section 7).
    """

    status = 409
    code = ErrorCode.PROPOSAL_STALE

    def __init__(self, proposal_id: UUID, current: SceneRead) -> None:
        super().__init__("proposal stale")
        self.proposal_id = proposal_id
        self.current = current

    def payload(self) -> dict[str, object]:
        return coded(
            self.code, proposal_id=str(self.proposal_id), scene=self.current.model_dump(mode="json")
        )


class HunkAlreadyDecidedError(CodedError):
    """An accept or discard arrived for a hunk that was already decided.

    Review is exactly-once (the ``EntitySuggestion`` rule): the second
    decision on either door refuses as the named 409 and changes nothing,
    whoever won the first decision.
    """

    status = 409
    code = ErrorCode.HUNK_ALREADY_DECIDED

    def __init__(self, proposal_id: UUID, hunk_id: UUID) -> None:
        super().__init__("hunk already decided")
        self.proposal_id = proposal_id
        self.hunk_id = hunk_id

    def payload(self) -> dict[str, object]:
        return coded(self.code, proposal_id=str(self.proposal_id), hunk_id=str(self.hunk_id))


class SelectionUnresolvedError(DomainError):
    """The carried passage does not resolve to exactly one place in the scene.

    Absent (the body moved since the selection was taken) and ambiguous (the
    passage occurs more than once, so no single ``base_start`` is honest)
    are one refusal: the writer narrows the selection or refreshes the
    scene and tries again. Nothing is generated and nothing stored.
    """

    status = 409

    def __init__(self, message: str = "selection does not match the scene exactly once") -> None:
        super().__init__(message)


class ProposalProviderError(CodedError):
    """The rewrite generation could not run: the provider died or refused.

    The JSON face's provider failure (the streaming faces answer frames):
    the coded 502 names the failure without leaking provider text into the
    response beyond the exception's own sentence.
    """

    status = 502
    code = ErrorCode.PROVIDER_ERROR

    def __init__(self, message: str) -> None:
        super().__init__(message)


class ArchiveTooLargeError(DomainError):
    """The archive is larger than MAX_ARCHIVE_BYTES."""

    status = 413

    def __init__(self, message: str = "archive too large") -> None:
        super().__init__(message)


class ArchiveInvalidError(CodedError):
    """The archive is unreadable or malformed; `file` names the offender."""

    status = 422
    code = ErrorCode.ARCHIVE_INVALID

    def __init__(self, file: str, reason: str) -> None:
        super().__init__(f"{file}: {reason}")
        self.file = file
        self.reason = reason

    def payload(self) -> dict[str, object]:
        return coded(self.code, file=self.file, reason=self.reason)


class ForeignContainerError(CodedError):
    """A foreign container the import refuses; the code names the class.

    The interchange's own refusal (an unknown format, an unreadable or
    oversized container, an encrypted entry, entity-unsafe XML, a manuscript
    without any title source), translated from the kernel's ContainerRefused:
    the stable code carries the sentence in de/en/fr, `file` names the entry
    or part at fault (`<archive>` when none is), `reason` stays the
    technical detail for logs and tests.
    """

    status = 422

    def __init__(self, code: ErrorCode, file: str, reason: str) -> None:
        self.code = code
        self.file = file
        self.reason = reason
        super().__init__(f"{file}: {reason}")

    def payload(self) -> dict[str, object]:
        return coded(self.code, file=self.file, reason=self.reason)


class DuplicateSeriesError(DomainError):
    """The user already owns a series with this name, case-insensitively —
    one atelier, one series per name (the settings select resolves links by
    title)."""

    status = 409

    def __init__(self, message: str = "series title already exists") -> None:
        super().__init__(message)


class FieldRefusedError(DomainError, ValueError):
    """The request breaks a field contract; `fields` names them.

    The settings gate's pattern: each field becomes a 422 loc entry, so the
    client learns exactly which input was refused.
    """

    status = 422

    def __init__(self, fields: tuple[str, ...], message: str) -> None:
        super().__init__(message)
        self.fields = fields

    def response_detail(self) -> list[dict[str, object]]:
        return field_refusal_detail(self.fields, lambda field: str(self))


class CommentPassageNotFoundError(DomainError):
    """The passage quote is not in the saved text the comment would cite.

    The race answer, not a client bug: with the editor's flush gate the
    words were saved before the quote was sent, so a miss means the saved
    prose moved (or never carried the passage). Creation writes nothing.
    """

    status = 422

    def __init__(self, message: str = "passage not in saved text") -> None:
        super().__init__(message)


class CommentAmbiguousError(DomainError):
    """The quote matches several places even with the client's context.

    ``candidates`` is how many places survived the context filter -- the
    count the refusal names, so the door is "select more text around the
    passage", never a guess (design 6.3). Creation writes nothing.
    """

    status = 422

    def __init__(self, candidates: int) -> None:
        super().__init__(f"ambiguous passage: {candidates} candidates match")
        self.candidates = candidates

    def response_detail(self) -> dict[str, object]:
        return {"detail": str(self), "candidates": self.candidates}


class SeriesNotFoundError(NotFoundError):
    """The series does not exist or belongs to another user — one answer,
    the novel's absence rule (404)."""

    def __init__(self, message: str = "series not found") -> None:
        super().__init__(message)


class DuplicateSeriesVolumeError(DomainError):
    """Another volume of this series already carries that number —
    one number per series (Contract 2.6, Decision 4 = A). The database's
    partial unique index is the backstop; this is its named 409."""

    status = 409

    def __init__(self, message: str = "series volume already exists") -> None:
        super().__init__(message)


class SeriesCanonConflictError(DomainError):
    """Deleting a series that still owns shared canon needs the caller's
    explicit choice (Contract 2.6, Decision 3 = A): the 409 body carries
    the real count and the blockers (the kernel's per-volume counts) so
    the surface can name what stands in the way instead of guessing.
    The delete path refuses while the count stands, and the unlink door
    answers with the same body while this novel's overlays or edges into
    the old series' canon stand."""

    status = 409

    def __init__(
        self,
        canon_count: int = 0,
        *,
        blockers: list[dict[str, object]] | None = None,
        message: str = "series still owns canon",
    ) -> None:
        super().__init__(message)
        self.canon_count = canon_count
        self.blockers = blockers or []

    def response_body(self) -> dict[str, object]:
        return {
            "detail": str(self),
            "canon_count": self.canon_count,
            "blockers": self.blockers,
        }
