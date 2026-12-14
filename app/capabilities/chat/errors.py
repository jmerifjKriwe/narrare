"""Chat interview errors, split out of interviews.py: the coded refusal
hierarchy the router translates and freechat imports. interviews.py
re-exports them, so existing import paths stand.
"""

from app.kernel.errors import CodedError, ErrorCode, coded_detail


class InterviewRefusalError(CodedError):
    """A refusal answered as ``{"detail": {"code": …, "detail": …}}``."""

    status: int = 400
    code: ErrorCode

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self))


class InterviewNotFoundError(InterviewRefusalError):
    """The session or novel is absent, or another user's: one indistinguishable answer."""

    status = 404
    code = ErrorCode.NOT_FOUND


class SessionClosedError(InterviewRefusalError):
    """The interview was ended; its transcript is read-only."""

    status = 409
    code = ErrorCode.SESSION_CLOSED


class InterviewValidationError(InterviewRefusalError):
    """A body outside the mode's contract, with the reason's own code."""

    status = 422

    def __init__(self, code: ErrorCode, detail: str) -> None:
        self.code = code
        super().__init__(detail)


class ExtractionFailedError(InterviewRefusalError):
    """Twice-unreadable model answer; nothing was written."""

    status = 502
    code = ErrorCode.EXTRACTION_FAILED


class ProviderUnavailableError(InterviewRefusalError):
    """No serving tier answered for ``chat.ask``; the cascade's reason rides along."""

    status = 502
    code = ErrorCode.PROVIDER_UNAVAILABLE


class ProviderCallError(InterviewRefusalError):
    """The provider call died; the class is named so the reader knows what failed."""

    status = 502
    code = ErrorCode.PROVIDER_ERROR


class PromptRefusedError(InterviewRefusalError):
    """The interview prompt's effective source no longer renders."""

    status = 502
    code = ErrorCode.PROMPT_REFUSED
