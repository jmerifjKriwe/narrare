"""The author voice profile's refusals: the addressed scope answers 404
when it holds no row (or the novel is absent or another user's — the two
are one answer), and subject-kind fields the author may not carry answer
400 (contract 2.3, spec 5.2). The UI renders the blank form on the 404."""

from app.kernel.errors import DomainError


class AuthorVoiceProfileNotFoundError(DomainError, LookupError):
    """No author voice profile stands at the addressed scope, or the novel
    it names is absent or belongs to another user."""

    status = 404

    def __init__(self, message: str = "voice profile not found") -> None:
        super().__init__(message)


class InvalidAuthorVoiceProfileError(DomainError, ValueError):
    """The author voice-profile PATCH breaks the subject contract: the body
    carries the psychological block (want/need/lie), which is character-only.
    The kernel rule names the fields; this refusal answers 400 (spec 5.2/D7),
    never a silent ignore."""

    status = 400

    def __init__(self, message: str = "invalid voice profile") -> None:
        super().__init__(message)
