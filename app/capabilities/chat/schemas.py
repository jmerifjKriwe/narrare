"""Request and response shapes for the chat capability."""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from typing import Literal, Self
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.capabilities.chat.prompts import RETRIEVAL_LIMIT

TurnAct = Literal[
    "accept-suggestion",
    "no-idea",
    "fill-all",
    "reject-suggestion",
    "drop-suggestions",
]
"""The writer's five choices on a turn, exactly as the wire names them."""


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=RETRIEVAL_LIMIT, ge=1, le=20)


class SourceRead(BaseModel):
    chunk_id: UUID
    document_title: str
    text: str


class EmbeddingMismatchDetail(BaseModel):
    """Identify incompatible stored and current embedding widths."""

    code: Literal["embedding-mismatch"]
    stored: int
    found: int


class EmbeddingMismatchRead(BaseModel):
    """The HTTP 409 body returned when source embeddings are incompatible."""

    detail: EmbeddingMismatchDetail


class SessionNotFoundDetail(BaseModel):
    """The absent-session refusal's facts: the code and its sentence."""

    code: Literal["not-found"]
    detail: str


class SessionNotFoundBody(BaseModel):
    """The absent-session wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: SessionNotFoundDetail


class SessionClosedDetail(BaseModel):
    """The ended-interview refusal's facts: the code and its sentence."""

    code: Literal["session-closed"]
    detail: str


class SessionClosedBody(BaseModel):
    """The ended-interview wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: SessionClosedDetail


class SuggestionMismatchDetail(BaseModel):
    """The stale-suggestion refusal's facts: the code and its sentence."""

    code: Literal["suggestion-mismatch"]
    detail: str


class SuggestionMismatchBody(BaseModel):
    """The stale-suggestion wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: SuggestionMismatchDetail


class InterviewNotConfiguredDetail(BaseModel):
    """The turn lane's missing-model facts: the code and, when the
    refusal carries one, its sentence — the not-configured payload and
    the user's own AI switch."""

    code: Literal["llm-not-configured", "ai-disabled"]
    detail: str | None = None


class InterviewNotConfiguredBody(BaseModel):
    """The turn lane's missing-model wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: InterviewNotConfiguredDetail


class ProviderRefusalDetail(BaseModel):
    """A provider-side turn refusal's facts: one of the four codes the
    turn lane answers 502 with, and its sentence."""

    code: Literal["extraction-failed", "provider-unavailable", "provider-error", "prompt-refused"]
    detail: str


class ProviderRefusalBody(BaseModel):
    """The provider refusal's wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: ProviderRefusalDetail


class InterviewValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so
    the documented 422 union covers both bodies the turn can answer
    with."""

    loc: list[str | int]
    msg: str
    type: str


class InterviewValidationBody(BaseModel):
    """The framework's own 422 body, mirrored for the union beside the
    suggestion refusal — FastAPI builds its schema from a dict, so
    nothing imports."""

    detail: list[InterviewValidationItem]


class InterviewOpenRefusalDetail(BaseModel):
    """The open-session refusal's facts: the code naming the refused
    mode or entity type, and its sentence."""

    code: Literal["mode-unknown", "entity-type-required", "entity-type-unknown"]
    detail: str


class InterviewOpenRefusalBody(BaseModel):
    """The open-session refusal's wire body: the facts nested under
    ``detail``, as every ``HTTPException`` body is."""

    detail: InterviewOpenRefusalDetail


class FreeChatRefusalDetail(BaseModel):
    """The free-chat lane's refusal facts: the code naming the refused state
    and its sentence."""

    code: Literal["mode-unknown", "no-context"]
    detail: str


class FreeChatRefusalBody(BaseModel):
    """The free-chat refusal's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: FreeChatRefusalDetail


class SessionCreate(BaseModel):
    """The door's request: one novel, one mode, and the type the panel fixed."""

    mode: str
    novel_id: UUID
    entity_type: str | None = None
    target_id: UUID | None = None

    @model_validator(mode="after")
    def _free_mode_carries_no_entity(self) -> Self:
        """The free chat is novel-scoped only: an entity type or a target refuses.

        The boundary is the schema's, so a free-mode body that sets either
        answers the framework's 422 before the service sees it; the entity
        mode's own checks stay coded refusals in the service.
        """
        if self.mode == "chat.free" and (
            self.entity_type is not None or self.target_id is not None
        ):
            raise ValueError("the free chat carries no entity type or target")
        return self


class TurnCreate(BaseModel):
    """One writer turn: what the panel sent, and the choice it named.

    ``text`` may be empty only for ``accept-suggestion``: there the server
    stores the settled suggestion's own text, never the client's words.
    """

    text: str = Field(max_length=4000)
    act: TurnAct | None = None

    @model_validator(mode="after")
    def _text_required_unless_accepting(self) -> Self:
        """Every other act needs the writer's text; accepting may send none."""
        if not self.text and self.act != "accept-suggestion":
            raise ValueError("the turn needs text")
        return self


class FreeTurnCreate(BaseModel):
    """One free-chat turn: what the writer sent, or a regenerate of the last answer.

    ``text`` may be empty only when ``regenerate`` asks for a second answer to
    the stored question; the two shapes never mix.
    """

    text: str = Field(default="", max_length=4000)
    regenerate: bool = False

    @model_validator(mode="after")
    def _text_required_unless_regenerating(self) -> Self:
        """A send needs its text; a regenerate answers the stored question again."""
        if self.regenerate and self.text:
            raise ValueError("a regenerate carries no new text")
        if not self.regenerate and not self.text:
            raise ValueError("the turn needs text")
        return self


class SuggestedParts(BaseModel):
    """Which slot values the model proposed rather than the writer.

    A list slot carries its provenance per item: the values that are suggested.
    """

    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    content: bool = False


class ProposedRelation(BaseModel):
    """One proposed relation, with the provenance the server decided."""

    target: str
    type: str
    note: str = ""
    suggested: bool = False


class Proposal(BaseModel):
    """The dialog's draft: the slot set, its marks and the proposed relations."""

    name: str | None = None
    name_suggested: bool = False
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    content: str = ""
    suggested: SuggestedParts = Field(default_factory=SuggestedParts)
    relations: list[ProposedRelation] = Field(default_factory=list[ProposedRelation])


class SessionSummary(BaseModel):
    """One row of the novel's session list: identity, type and the draft's name.

    The list renders a header and a state per session, so it carries no
    proposal — opening the session reads the transcript and the draft.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    novel_id: UUID
    mode: str
    entity_type: str | None
    target_id: UUID | None
    name: str | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SessionRead(BaseModel):
    """One interview as every read shows it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    novel_id: UUID
    mode: str
    entity_type: str | None
    target_id: UUID | None
    proposal: Proposal | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TurnRead(BaseModel):
    """One transcript line and its suggestion state."""

    model_config = ConfigDict(from_attributes=True)

    seq: int
    role: str
    text: str
    act: str | None
    suggestion: str | None
    suggestion_state: str | None
    created_at: datetime


class SessionDetail(SessionRead):
    """The session with its transcript, up to the read limit, oldest first."""

    turns: list[TurnRead]


class SessionList(BaseModel):
    """The novel's interviews: open first, then closed, newest first in each state.

    Up to ``SESSION_LIST_LIMIT`` in each state.
    """

    items: list[SessionSummary]


class TurnReadback(BaseModel):
    """What one turn answered: the reply, the merged proposal, the suggestion."""

    reply: str | None
    proposal: Proposal | None
    suggestion: str | None
    seq: int
