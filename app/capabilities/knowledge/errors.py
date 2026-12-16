"""Knowledge's domain errors, split out of the service module: the coded
and domain refusals the router translates and the tests import. The service
module re-exports them, so existing import paths stand.
"""

from app.kernel.contracts.models import MAX_RELATIONS
from app.kernel.errors import CodedError, DomainError, ErrorCode, coded_detail


class EmptyDocumentError(CodedError):
    """The upload carries no text to embed."""

    status = 422
    code = ErrorCode.DOCUMENT_EMPTY

    def __init__(self, message: str = "document is empty") -> None:
        super().__init__(message)


class DocumentTooLargeError(DomainError):
    """The upload is larger than MAX_UPLOAD_BYTES."""

    status = 413

    def __init__(self, message: str = "document too large") -> None:
        super().__init__(message)


class NothingStaleError(DomainError):
    """Every document already sits inside the active generation; there is
    nothing for the re-embed job to move."""

    status = 409

    def __init__(self, message: str = "nothing to re-embed") -> None:
        super().__init__(message)


class NotFoundError(DomainError):
    """The row does not exist or belongs to another user; the two are one answer.

    The message is the resource sentence the surface answers — ``document
    not found``, ``novel not found``, ``entity not found`` …; the default keeps a
    bare raise honest.
    """

    status = 404

    def __init__(self, message: str = "not found") -> None:
        super().__init__(message)


class NovelNotFoundError(CodedError):
    """An entity create names an absent or unowned novel: this door's 404
    is the coded ``not-found`` refusal its schema declares, where the novel
    list doors answer the plain sentence."""

    status = 404
    code = ErrorCode.NOT_FOUND

    def __init__(self, message: str = "novel not found") -> None:
        super().__init__(message)


class AlreadyReviewedError(DomainError):
    """The suggestion was accepted or discarded before; review is exactly-once."""

    status = 409

    def __init__(self, message: str = "suggestion already reviewed") -> None:
        super().__init__(message)


class FindingAlreadyReviewedError(DomainError):
    """The finding was acknowledged or dismissed before; review is exactly-once."""

    status = 409

    def __init__(self, message: str = "finding already reviewed") -> None:
        super().__init__(message)


class InvalidEntityUpdateError(CodedError, ValueError):
    """The update breaks the entity contract: a blank or over-long name, a
    type outside the extraction vocabulary, or a blank or over-long alias
    or tag. ``field`` names which one, so the surface can mark it."""

    status = 422
    code = ErrorCode.ENTITY_INVALID

    def __init__(self, message: str, *, field: str) -> None:
        super().__init__(message)
        self.field = field

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), field=self.field)


class SelfMergeError(DomainError):
    """The merge names its own source as the target; folding a row into
    itself is a no-op with a delete's blast radius, so it is refused."""

    status = 422

    def __init__(self, message: str = "an entity cannot merge into itself") -> None:
        super().__init__(message)


class CrossNovelMergeError(DomainError):
    """The merge names a target in another novel; a merge folds two entries
    of one story, so the relation is invalid — the target row is neither
    missing nor the caller's to discard."""

    status = 422

    def __init__(self, message: str = "an entity cannot merge into another novel's entity") -> None:
        super().__init__(message)


class InvalidRelationError(CodedError, ValueError):
    """The relation breaks its contract: a blank or over-long relation_type."""

    status = 422
    code = ErrorCode.ENTITY_INVALID

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, f"relation type: {self}", field="relation type")


class RelationExistsError(DomainError):
    """The same directed edge between the same two rows already carries
    this relation_type; the edge, not the wording, is the duplicate."""

    status = 409

    def __init__(self, message: str = "this relation exists already") -> None:
        super().__init__(message)


class DuplicateRelationRowError(CodedError):
    """A create's relation line repeats an earlier line: ``row`` is the
    duplicate line's index in the sent list."""

    status = 422
    code = ErrorCode.RELATION_DUPLICATE

    def __init__(self, row: int) -> None:
        super().__init__(f"relation row {row} duplicates an earlier relation")
        self.row = row

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), row=self.row)


class RelationLimitError(CodedError, ValueError):
    """A create carries more relation lines than ``MAX_RELATIONS``.

    ``row`` is the first line over the bound, in the request list's
    indexing, so the answer can name the row the writer has to remove.
    """

    status = 422
    code = ErrorCode.RELATION_LIMIT

    def __init__(self, row: int) -> None:
        super().__init__(f"a create carries at most {MAX_RELATIONS} relation lines")
        self.row = row

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), row=self.row)


class RelationTargetInvalidError(CodedError, ValueError):
    """A create's relation line names an entity outside the novel.

    ``index`` is the refused line's position in the request's list, so the
    answer can name the row the writer has to correct.
    """

    status = 422
    code = ErrorCode.RELATION_TARGET_INVALID

    def __init__(self, index: int) -> None:
        super().__init__(f"relation row {index} names an entity outside the novel")
        self.index = index

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), row=self.index)


class InvalidVoiceProfileError(DomainError):
    """The voice-profile PATCH breaks the subject contract: the entity is
    not a character, or the body carries fields the character subject may
    not hold. The kernel rule names the fields; this refusal answers 400
    (contract 2.3, spec 5.2/D9), never a silent ignore."""

    status = 400

    def __init__(self, message: str = "invalid voice profile") -> None:
        super().__init__(message)
