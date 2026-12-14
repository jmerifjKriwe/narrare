"""Settings model errors, split out of models_service.py: the coded and
domain refusals the router translates. models_service.py re-exports
them, so existing import paths stand.
"""

from app.kernel.errors import CodedError, DomainError, ErrorCode, coded_detail, field_refusal_detail


class ProfileNotFoundError(DomainError, LookupError):
    """No profile of the user's carries the id.

    The wire sentence is the canonical ``profile not found``; the raised
    message keeps the id for the log.
    """

    status = 404

    def response_detail(self) -> str:
        return "profile not found"


class ProfileRefusedError(DomainError, ValueError):
    """The gate refuses this create or update; ``fields`` names the columns."""

    status = 422

    def __init__(self, fields: tuple[str, ...], message: str) -> None:
        super().__init__(message)
        self.fields = fields

    def message_for(self, field: str) -> str:
        return str(self)

    def type_for(self, field: str) -> str:
        return "value_error"

    def response_detail(self) -> list[dict[str, object]]:
        return field_refusal_detail(self.fields, self.message_for, self.type_for)


class OutputProfileRefusedError(CodedError, ValueError):
    """An assignment's output choice missed the model's known ceiling.

    ``limit`` is that ceiling — the fact the 422 carries beside the field, so
    the task editor can name the number and the choices that fit instead of
    repeating the generic refusal sentence.
    """

    status = 422
    code = ErrorCode.OUTPUT_PROFILE

    def __init__(self, message: str, *, limit: int) -> None:
        super().__init__(message)
        self.fields = ("output_profile",)
        self.limit = limit

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), field="output_profile", limit=self.limit)


class DefaultProfileError(CodedError, RuntimeError):
    """The default model cannot be deleted; the message names the way out."""

    status = 409
    code = ErrorCode.DEFAULT_PROFILE


class DefaultProfileRaceError(CodedError, RuntimeError):
    """Another create or default swap made its model the default first.

    The create race and the two-swap race both land here; only one default may
    exist.
    """

    status = 409
    code = ErrorCode.DEFAULT_PROFILE
