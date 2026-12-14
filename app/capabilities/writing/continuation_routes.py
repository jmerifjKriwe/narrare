"""Scene continuation stream route, split out of router.py: handlers delegating to WritingService.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from collections.abc import AsyncGenerator  # noqa: TC003
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter
from sqlalchemy import select

from app.capabilities.writing.deps import SSE_HEADERS, ServiceDep, UserDep, logger
from app.capabilities.writing.schemas import SceneContinue, WritingErrorRead
from app.kernel.context import BudgetImpossibleError
from app.kernel.contracts.models import Chapter, Scene
from app.kernel.errors import ErrorCode
from app.kernel.llm.audit import audited_stream
from app.kernel.llm.contract import CompletionRequest, Message
from app.kernel.llm.resolution import AiDisabled, ResolvedProvider, resolve_provider
from app.kernel.llm.streaming import (
    FinalizingStreamingResponse,
    answer_events,
    error_events,
)
from app.kernel.prompts import PromptRenderError
from app.kernel.secrets import KeyUnavailableError

router = APIRouter(prefix="/api/writing", tags=["writing"])


def _continuation_events(
    resolved: ResolvedProvider, prompt: str, novel_id: UUID | None, user_id: UUID
) -> AsyncGenerator[str]:
    """Deltas, then done — or an error frame if the provider dies mid-stream.

    The editor appends what arrived and autosaves it; a silent close would look
    like a finished continuation. The request carries the wire facts: the
    resolved profile's temperature where it sets one, and ``max_tokens`` always
    — the output reservation is a wire cap, so the task's resolved output
    rides: the assignment's profile target, capped by the model's stored
    ceiling where one exists (W8). A profile always answers a number, so no
    default is invented when the facts leave the ceiling unknown. However the
    stream ends — done, error, disconnect, cancel — the call is audited
    (§3.4): success and failure alike leave their row, a disconnect records
    "stream interrupted".
    """
    request = CompletionRequest(
        messages=(Message(role="user", content=prompt),),
        temperature=resolved.temperature,
        max_tokens=resolved.resolved_output_tokens,
    )
    events = audited_stream(
        resolved,
        request,
        user_id=user_id,
        task_key="writing.continuation",
        novel_id=novel_id,
    )
    return answer_events(events, log="continuation stream failed")


@router.post(
    "/scenes/{scene_id}/continue",
    response_class=FinalizingStreamingResponse,
    status_code=200,
    responses={
        200: {
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "description": (
                        "Server-sent events: data frames of the continuation,"
                        " then one terminal event: done or error."
                    ),
                }
            }
        },
        404: {"model": WritingErrorRead, "description": "Scene not found"},
    },
)
async def continue_scene(
    scene_id: UUID,
    service: ServiceDep,
    user_id: UserDep,
    payload: SceneContinue | None = None,
) -> FinalizingStreamingResponse:
    """Stream a continuation for an owned scene; return HTTP 404 when it is not found.

    The unit is the scene (W4 §5): the context is the active scene's tail plus
    the book's earlier scenes nearest first. The SSE contract is the chapter
    endpoint's own, unchanged — the same frames, headers and coded refusals;
    only the unit and the context assembly moved onto scenes.

    The optional body carries the writer's instruction (W4 D5): an absent
    body or a carried ``null`` is today's continuation; a prompt outside the
    chat question's 1-2000 bound is the schema's 422 before any stream, and a
    prompt the window cannot hold is the coded budget frame below — never a
    partial answer.
    """
    # Resolution reads the user's profiles on the request's own session, so it
    # must run before the connection goes back. A profile whose key its tier
    # can no longer produce ends the stream with the coded error frame a dead
    # provider gets — no call ran, so no audit row.
    try:
        resolved = await resolve_provider(service.session, user_id, "writing.continuation")
    except KeyUnavailableError:
        logger.exception("continuation provider resolution failed")
        return FinalizingStreamingResponse(
            error_events(ErrorCode.KEY_UNAVAILABLE),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    if isinstance(resolved, AiDisabled):
        # The user's own switch: the one coded frame names the choice — not
        # the missing model. The stream is the surface, so this is not a 409
        # like the JSON faces.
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
    # The builder sizes its slices from the resolved facts; a pair whose output
    # reserve fills the window refused there — mapped like the lost key above:
    # the one coded error frame, no provider call, no audit row. The reserve is
    # the task's resolved output (the profile, capped at a stored ceiling), so
    # a profile can turn a pair the raw ceiling allowed into a refusal — the
    # honest answer, never a clamp. A prompt the effective chain refuses (an
    # override whose frame cannot hold its budget) is mapped the same way,
    # refused by name and never truncated.
    try:
        prompt = await service.continuation_prompt(
            scene_id,
            context_window=resolved.context_window,
            max_output_tokens=resolved.resolved_output_tokens,
            model=resolved.model,
            prompt=payload.prompt if payload is not None else None,
        )
    except BudgetImpossibleError:
        logger.exception("continuation budget refused")
        return FinalizingStreamingResponse(
            error_events(ErrorCode.BUDGET_REFUSED),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    except PromptRenderError:
        logger.exception("continuation prompt refused")
        return FinalizingStreamingResponse(
            error_events(ErrorCode.PROMPT_REFUSED),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    # The audit names the novel, so read its id before the response starts,
    # while the request's session is still open — one scalar, scoped to the
    # owner continuation_prompt already proved (plan §3.4). The scene reaches
    # its novel through the chapter it hangs off.
    novel_id = await service.session.scalar(
        select(Chapter.novel_id)
        .join(Scene, Scene.chapter_id == Chapter.id)
        .where(Scene.id == scene_id, Scene.user_id == user_id)
    )
    # The pooled connection goes back before the provider stream holds the
    # response open: nothing reads the database during the stream.
    await service.session.close()
    return FinalizingStreamingResponse(
        _continuation_events(resolved, prompt, novel_id, user_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
