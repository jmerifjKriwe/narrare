"""The interview's behaviour between storage and prompt: five reads and a turn.

A turn runs in three steps and never holds a transaction across the model call.
A short read hands back the session, its proposal and the newest turns, and
ends. The prompt renders and the provider resolves; that transaction ends too.
Then one transaction takes the session's lock, allocates the two turns' ``seq``,
merges the model's changes into the proposal as it stands under the lock and
commits the turn. Every provider attempt, successful or failed, is booked
anonymously and durably through ``book_attempt`` in its own shielded short
transaction before that commit lands (or before a failed turn raises), so an
attempt stays counted even though no turn lands; the turn's own rows stay in
the request's transaction.

The proposal is merged, not replaced: the model's answer is compared with the
proposal it was given, and only what it changed is written; untouched parts
come from the locked proposal, so a concurrent turn's fields survive. The
provenance is the server's, read from the act: new after ``fill-all`` is
suggested, new or changed after any other act is the writer's own, unchanged
keeps its mark.

The service is composed from seam mixins on the shared base in
interview_base.py (sessions, turns); the mode/transcript constants live
with the base and are re-exported here, so existing import paths stand.
"""

from app.capabilities.chat.errors import (
    ExtractionFailedError,
    InterviewNotFoundError,
    InterviewRefusalError,
    InterviewValidationError,
    PromptRefusedError,
    ProviderCallError,
    ProviderUnavailableError,
    SessionClosedError,
)
from app.capabilities.chat.interview_base import (
    MODE_FREE_CHAT,
    MODE_KNOWLEDGE_ENTITY,
    MODEL_ACTS,
    SESSION_MODES,
    TRANSCRIPT_LIMIT,
    TRANSCRIPT_READ_LIMIT,
    InterviewServiceBase,
)
from app.capabilities.chat.prompts import INTERVIEW_KEY
from app.capabilities.chat.sessions import SessionMixin
from app.capabilities.chat.turns import TurnMixin
from app.kernel.contracts.models import MAX_RELATIONS as MAX_RELATIONS

__all__ = [
    "INTERVIEW_KEY",
    "MAX_RELATIONS",
    "MODEL_ACTS",
    "MODE_FREE_CHAT",
    "MODE_KNOWLEDGE_ENTITY",
    "SESSION_MODES",
    "TRANSCRIPT_LIMIT",
    "TRANSCRIPT_READ_LIMIT",
    "ExtractionFailedError",
    "InterviewNotFoundError",
    "InterviewRefusalError",
    "InterviewService",
    "InterviewValidationError",
    "PromptRefusedError",
    "ProviderCallError",
    "ProviderUnavailableError",
    "SessionClosedError",
]


class InterviewService(TurnMixin, SessionMixin, InterviewServiceBase):
    """One user's interviews: open, list, read, take a turn, close."""
