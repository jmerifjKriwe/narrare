"""HTTP surface. Parses, delegates to the service, streams; no logic here."""

import json
from collections.abc import AsyncGenerator
from logging import getLogger
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.chat.freechat import FreeChatService, fits_profile_budget
from app.capabilities.chat.interviews import InterviewService
from app.capabilities.chat.schemas import (
    ChatRequest,
    EmbeddingMismatchRead,
    FreeChatRefusalBody,
    FreeTurnCreate,
    InterviewNotConfiguredBody,
    InterviewOpenRefusalBody,
    InterviewValidationBody,
    ProviderRefusalBody,
    SessionClosedBody,
    SessionCreate,
    SessionDetail,
    SessionList,
    SessionNotFoundBody,
    SessionRead,
    SessionSummary,
    SuggestionMismatchBody,
    TurnCreate,
    TurnReadback,
)
from app.capabilities.chat.service import ChatService
from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session
from app.kernel.embeddings import EmbeddingProvider, get_embedding_provider
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.audit import audited_stream
from app.kernel.llm.contract import CompletionRequest
from app.kernel.llm.resolution import AiDisabled, ResolvedProvider, resolve_provider
from app.kernel.llm.streaming import (
    FinalizingStreamingResponse,
    answer_events,
    error_events,
)
from app.kernel.prompts import PromptRenderError
from app.kernel.retrieval import Passage
from app.kernel.secrets import KeyUnavailableError

router = APIRouter(prefix="/api/chat", tags=["chat"])

logger = getLogger("narrare")

SSE_HEADERS = {"Cache-Control": "no-cache"}

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]
EmbeddingsDep = Annotated[EmbeddingProvider | AiDisabled | None, Depends(get_embedding_provider)]


def _service(session: SessionDep, user_id: UserDep, embeddings: EmbeddingsDep) -> ChatService:
    """Build the chat service with the request session, owner, and embeddings."""
    return ChatService(session, user_id, embeddings)


ServiceDep = Annotated[ChatService, Depends(_service)]


def _interview_service(session: SessionDep, user_id: UserDep) -> InterviewService:
    """Build the interview service with the request session and its owner."""
    return InterviewService(session, user_id)


InterviewServiceDep = Annotated[InterviewService, Depends(_interview_service)]


def _free_chat_service(
    session: SessionDep, user_id: UserDep, embeddings: EmbeddingsDep
) -> FreeChatService:
    """Build the free-chat service with the request session, owner, and embeddings."""
    return FreeChatService(session, user_id, embeddings)


FreeChatServiceDep = Annotated[FreeChatService, Depends(_free_chat_service)]


def _events(
    resolved: ResolvedProvider, prompt: str, passages: list[Passage], user_id: UUID
) -> AsyncGenerator[str]:
    """Sources first, then the answer, then done.

    The sources go out before the first token so the reader can show what the
    answer was built from while it is still arriving. A provider that dies
    mid-stream ends with an error frame instead of done: the reader cannot see
    a traceback, and a silent close would look like a finished answer. However
    the stream ends once the provider call has started — done, error,
    disconnect, cancel — the attempt is booked anonymously (§3.4); a
    disconnect before it leaves no booking, because no call ran.
    """
    sources = [
        {
            "chunk_id": str(passage.chunk_id),
            "document_title": passage.document_title,
            "text": passage.text,
        }
        for passage in passages
    ]
    events = audited_stream(
        resolved,
        CompletionRequest.user(prompt, max_tokens=resolved.resolved_output_tokens),
        user_id=user_id,
        task_key="chat.ask",
    )
    return answer_events(
        events,
        prelude=[f"data: {json.dumps({'sources': sources})}\n\n"],
        log="chat stream failed",
    )


@router.post(
    "/ask",
    response_class=FinalizingStreamingResponse,
    status_code=200,
    responses={
        200: {
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "description": (
                        "Server-sent events: data frames for the sources and the answer,"
                        " then one terminal event: done or error."
                    ),
                }
            }
        },
        409: {"model": EmbeddingMismatchRead, "description": "Incompatible source embeddings"},
    },
)
async def ask(
    payload: ChatRequest, service: ServiceDep, user_id: UserDep
) -> FinalizingStreamingResponse:
    """Stream a sourced answer; return HTTP 409 for incompatible source embeddings."""
    try:
        prompt, passages = await service.prepare(payload.question, payload.limit)
    except NotConfiguredError as error:
        # No embedding boundary serves retrieval: the one coded frame names
        # it — with the detail (the missing file's name) when the error
        # carries one; without it the frame stays byte-identical.
        facts: dict[str, str] = {"detail": str(error)} if error.detail else {}
        return FinalizingStreamingResponse(
            error_events(error.code, **facts),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    except PromptRenderError:
        # A prompt the effective chain refuses (an override that cannot render)
        # ends the stream the way the lost key below does: the one coded error
        # frame, refused by name and never swapped for the bundled template.
        logger.exception("chat prompt refused")
        return FinalizingStreamingResponse(
            error_events(ErrorCode.PROMPT_REFUSED),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    # Resolution reads the user's profiles on the request's own session, so it
    # must run before the connection goes back. A profile whose key its tier
    # can no longer produce ends the stream with the coded error frame a dead
    # provider gets — no call ran, so no usage booking.
    try:
        resolved = await resolve_provider(service.session, user_id, "chat.ask")
    except KeyUnavailableError:
        logger.exception("chat provider resolution failed")
        return FinalizingStreamingResponse(
            error_events(ErrorCode.KEY_UNAVAILABLE),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    if isinstance(resolved, AiDisabled):
        # The user's own switch: the one coded frame names the choice. The
        # stream is the surface, so this is not a 409 like the JSON faces.
        return FinalizingStreamingResponse(
            error_events(ErrorCode.AI_DISABLED),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    if resolved is None:
        # No tier serves: the one coded frame names the missing model. The
        # stream is the surface, so this is not a 409 like the JSON faces.
        return FinalizingStreamingResponse(
            error_events(ErrorCode.LLM_NOT_CONFIGURED),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    if not fits_profile_budget(resolved, prompt):
        # The rendered prompt exceeds the resolved profile's input room (or
        # its output reserve fills the window): no provider call, no usage row.
        logger.warning("chat budget refused")
        return FinalizingStreamingResponse(
            error_events(ErrorCode.BUDGET_REFUSED),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    # The pooled connection goes back before the provider stream holds the
    # response open: nothing reads the database during the stream.
    await service.session.close()
    return FinalizingStreamingResponse(
        _events(resolved, prompt, passages, user_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post(
    "/sessions",
    status_code=201,
    response_model=SessionRead,
    responses={
        404: {"model": SessionNotFoundBody, "description": "Novel not found"},
        422: {
            "model": InterviewOpenRefusalBody | InterviewValidationBody,
            "description": "A framework field list, or a coded mode/type refusal",
        },
    },
)
async def open_session(payload: SessionCreate, service: InterviewServiceDep) -> SessionRead:
    """Open an interview: mode, type, novel and any target decide; a coded 404 or 422."""
    session = await service.open_session(payload)
    return SessionRead.model_validate(session)


@router.get(
    "/sessions",
    response_model=SessionList,
    responses={
        404: {"model": SessionNotFoundBody, "description": "Novel not found"},
        422: {
            "model": InterviewOpenRefusalBody | InterviewValidationBody,
            "description": "A framework field list, or a coded mode refusal",
        },
    },
)
async def list_sessions(
    novel_id: UUID, service: InterviewServiceDep, mode: str | None = None
) -> SessionList:
    """The novel's sessions for this user, open first then closed, newest first per state.

    Up to ``SESSION_LIST_LIMIT`` per state. ``mode`` narrows the list to one
    mode's rows (``knowledge.entity`` for the interview, ``chat.free`` for the
    conversations); no mode lists every mode's rows, and an unknown mode
    answers the coded 422.
    """
    sessions = await service.list_sessions(novel_id, mode)
    return SessionList(items=[SessionSummary.model_validate(session) for session in sessions])


@router.get(
    "/sessions/{session_id}",
    response_model=SessionDetail,
    responses={404: {"model": SessionNotFoundBody, "description": "Session not found"}},
)
async def read_session(session_id: UUID, service: InterviewServiceDep) -> SessionDetail:
    """The session with its transcript, up to ``TRANSCRIPT_READ_LIMIT`` turns, oldest first."""
    session = await service.read_session(session_id)
    return SessionDetail.model_validate(session)


@router.post(
    "/sessions/{session_id}/turns",
    response_model=TurnReadback,
    responses={
        404: {"model": SessionNotFoundBody, "description": "Session not found"},
        409: {
            "model": SessionClosedBody | InterviewNotConfiguredBody,
            "description": "The interview ended, or no model serves the turn",
        },
        422: {
            "model": InterviewValidationBody | SuggestionMismatchBody,
            "description": "A framework field list, or a stale suggestion",
        },
        502: {
            "model": ProviderRefusalBody,
            "description": "The provider could not answer the turn",
        },
    },
)
async def take_turn(
    session_id: UUID, payload: TurnCreate, service: InterviewServiceDep
) -> TurnReadback:
    """Take one turn; the refusal names why nothing (or only the marks) moved."""
    return await service.take_turn(session_id, payload)


@router.post(
    "/sessions/{session_id}/turns/stream",
    response_class=FinalizingStreamingResponse,
    status_code=200,
    responses={
        200: {
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "description": (
                        "Server-sent events: the sources prelude, the answer deltas,"
                        " then one terminal event: done or error."
                    ),
                }
            }
        },
        404: {"model": SessionNotFoundBody, "description": "Session not found"},
        409: {
            "model": EmbeddingMismatchRead | SessionClosedBody,
            "description": "Incompatible source embeddings, or the session ended",
        },
        422: {
            "model": InterviewValidationBody | FreeChatRefusalBody,
            "description": "A framework field list, or a coded mode/context refusal",
        },
    },
)
async def stream_free_turn(
    session_id: UUID, payload: FreeTurnCreate, service: FreeChatServiceDep, user_id: UserDep
) -> FinalizingStreamingResponse:
    """Stream one free-chat turn; the refusals before the stream opens stay JSON."""
    events = await service.stream_turn(session_id, payload)
    return FinalizingStreamingResponse(
        events,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post(
    "/sessions/{session_id}/close",
    response_model=SessionRead,
    responses={
        404: {"model": SessionNotFoundBody, "description": "Session not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def close_session(session_id: UUID, service: InterviewServiceDep) -> SessionRead:
    """End the interview; closing an already closed session answers it unchanged."""
    session = await service.close_session(session_id)
    return SessionRead.model_validate(session)
