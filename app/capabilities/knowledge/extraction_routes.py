"""Extraction start, split out of router.py.
The facade in router.py mounts them in the original order.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.knowledge.deps import ServiceDep  # noqa: TC001
from app.capabilities.knowledge.extraction import plan_read
from app.capabilities.knowledge.schemas import (
    AcceptRead,
    AnalysisPlanRead,
    EntityRead,
    ExtractionAccepted,
    ExtractionRequest,
    JobLaneBusyBody,
    KeyUnavailableBody,
    KnowledgeErrorRead,
    LlmNotConfiguredBody,
    PlanRefusalBody,
    SkippedRelationRead,
    SuggestionRead,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.post(
    "/extraction/{novel_id}",
    response_model=ExtractionAccepted,
    status_code=202,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel or chapter not found"},
        409: {
            "model": KnowledgeErrorRead | LlmNotConfiguredBody | JobLaneBusyBody | PlanRefusalBody,
            "description": (
                "Setup required, no model serves, the prompt cannot render,"
                " the plan is stale, its budget leaves no room, or the lane"
                " already holds a job"
            ),
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The serving profile's key cannot be produced",
        },
    },
)
async def start_extraction(
    novel_id: UUID, payload: ExtractionRequest, service: ServiceDep
) -> ExtractionAccepted:
    """Enqueue entity extraction for a chapter. The worker does the rest; poll
    ``GET /api/jobs/{job_id}`` — the row's state is the answer.

    One extraction runs per novel at a time. Asking again while its job is
    queued for the same chapter answers that job's id (202). A queued job for
    another chapter, or any running job, is HTTP 409 with the coded
    ``job-lane-busy`` detail naming that job: a running job already read its
    inputs, so it cannot cover the requested chapter's edits.

    The provider refusal comes first: without a serving model the answer is
    HTTP 409 ``llm-not-configured`` and no job lands. Once a provider serves,
    HTTP 404 names an absent or unowned novel or chapter, including a chapter
    from a different novel. Respond with HTTP 409 when setup is required, or
    when the novel's extraction lane holds work this request cannot reuse.
    """
    job = await service.enqueue_extraction(novel_id, payload.chapter_id, payload.plan_digest)
    return ExtractionAccepted(job_id=job.id)


@router.get(
    "/extraction/{novel_id}/plan",
    response_model=AnalysisPlanRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel or chapter not found"},
        409: {
            "model": KnowledgeErrorRead | LlmNotConfiguredBody | PlanRefusalBody,
            "description": (
                "Setup required, no model serves, the prompt cannot render,"
                " or the chapter does not fit the model's context window"
            ),
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The serving profile's key cannot be produced",
        },
    },
)
async def preview_extraction(
    novel_id: UUID, chapter_id: UUID, service: ServiceDep
) -> AnalysisPlanRead:
    """The read-only preview of one chapter's extraction plan.

    Resolves the serving provider, loads the owned novel, chapter and scenes,
    renders the effective prompt and computes the plan and its digest. Makes
    no provider call and writes nothing; raise HTTP 404 for an absent or
    unowned novel or chapter, HTTP 409 for provider refusals or a budget that
    leaves no user-text room.
    """
    plan = await service.plan_extraction(novel_id, chapter_id)
    return plan_read(plan)


@router.get(
    "/novels/{novel_id}/entities",
    response_model=list[EntityRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_entities(
    novel_id: UUID,
    service: ServiceDep,
    type: str | None = None,  # pylint: disable=redefined-builtin
    tag: str | None = None,
    q: str | None = None,
    include_overridden: bool = False,
) -> list[EntityRead]:
    """The novel's entities: filtered by type and tag, or fuzzy-found by q
    (the trigram tier); unfiltered, oldest first.

    Raise HTTP 404 for an absent or unowned novel.
    """
    entities = await service.list_entities(
        novel_id, type=type, tag=tag, q=q, include_overridden=include_overridden
    )
    return [EntityRead.model_validate(entity) for entity in entities]


@router.get(
    "/novels/{novel_id}/suggestions",
    response_model=list[SuggestionRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_suggestions(
    novel_id: UUID,
    service: ServiceDep,
    status: Literal["pending", "accepted", "discarded"] = "pending",
) -> list[SuggestionRead]:
    """The novel's suggestions in one review state; pending is the queue.

    Return them oldest first; raise HTTP 404 for an absent or unowned novel.
    """
    suggestions = await service.list_suggestions(novel_id, status)
    return [SuggestionRead.model_validate(suggestion) for suggestion in suggestions]


@router.post(
    "/suggestions/{suggestion_id}/accept",
    response_model=AcceptRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Suggestion not found"},
        409: {
            "model": KnowledgeErrorRead,
            "description": "Suggestion already reviewed, or a relation that exists already",
        },
    },
)
async def accept_suggestion(suggestion_id: UUID, service: ServiceDep) -> AcceptRead:
    """Accept: the entity is created, its proposed relations placed, and the
    suggestion consumed, once.

    Return the entity and the proposals that could not be placed — a target
    still pending, absent, or ambiguous (D8); the UI announces them once,
    and no ledger keeps them. Raise HTTP 404 for an absent or unowned
    suggestion, or HTTP 409 for an already reviewed suggestion.
    """
    entity, skipped = await service.accept_suggestion(suggestion_id)
    return AcceptRead(
        entity=EntityRead.model_validate(entity),
        skipped_relations=[
            SkippedRelationRead(target_name=skip.target_name, relation_type=skip.relation_type)
            for skip in skipped
        ],
    )


@router.post(
    "/suggestions/{suggestion_id}/discard",
    response_model=SuggestionRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Suggestion not found"},
        409: {"model": KnowledgeErrorRead, "description": "Suggestion already reviewed"},
    },
)
async def discard_suggestion(suggestion_id: UUID, service: ServiceDep) -> SuggestionRead:
    """Discard: the suggestion is consumed without creating anything.

    Return the suggestion; raise HTTP 404 for an absent or unowned suggestion,
    or HTTP 409 for an already reviewed suggestion.
    """
    suggestion = await service.discard_suggestion(suggestion_id)
    return SuggestionRead.model_validate(suggestion)
