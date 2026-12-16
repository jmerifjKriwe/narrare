"""Notes domain errors: the coded 404 and the sentence refusals.

Split out of the service module, the knowledge/planning shape: the router
declares these bodies, the central error handler answers them.
"""

from app.kernel.errors import CodedError, DomainError, ErrorCode


class NoteNotFoundError(CodedError):
    """The note is absent or belongs to another user; the two are one answer.

    The door's 404 is the coded ``not-found`` refusal its schema declares
    (``NoteNotFoundBody``), where a foreign row reads as missing, never as
    an oracle.
    """

    status = 404
    code = ErrorCode.NOT_FOUND

    def __init__(self, message: str = "note not found") -> None:
        super().__init__(message)


class NoteRefusedError(DomainError, ValueError):
    """A note write the scratchpad law refuses: a blank body, a type
    outside the contract set, an over-long title, or tags past the
    normalization limits. The sentence names the reason in ``detail``."""

    status = 422
