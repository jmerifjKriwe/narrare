"""Consistency-check and finding routes, split out of router.py.
The facade in router.py mounts them in the original order.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.knowledge.deps import ServiceDep  # noqa: TC001
from app.capabilities.knowledge.schemas import (
    AnalysisPlanRead,
    ConsistencyAccepted,
    ConsistencyRequest,
    FindingRead,
    JobLaneBusyBody,
    KeyUnavailableBody,
    KnowledgeErrorRead,
    LlmNotConfiguredBody,
    PlanRefusalBody,
    plan_read,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.post(
    "/consistency/{novel_id}",
    response_model=ConsistencyAccepted,
    status_code=202,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        409: {
            "model": KnowledgeErrorRead | LlmNotConfiguredBody | JobLaneBusyBody | PlanRefusalBody,
            "description": (
                "Setup required, no model serves, the prompt cannot render,"
                " a required digest is missing, a supplied digest does not"
                " match the current plan, or the lane holds a job this request"
                " cannot reuse"
            ),
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The serving profile's key cannot be produced",
        },
    },
)
async def start_consistency(
    novel_id: UUID,
    service: ServiceDep,
    payload: ConsistencyRequest | None = None,
) -> ConsistencyAccepted:
    """Enqueue the whole-novel consistency check. The worker does the rest;
    poll ``GET /api/jobs/{job_id}`` — the row's state is the answer.

    A current plan of zero or one call does not require a digest. A missing
    digest for two or more calls, or any supplied digest that does not match
    the current plan, returns HTTP 409 ``proposal-stale`` before enqueue.

    In this novel's consistency lane, a queued job is returned with its
    existing ID (202) only if its saved binding is valid and both the digest
    and call count match the current plan. A running job or a queued job whose
    binding cannot be reused returns HTTP 409 ``job-lane-busy`` with the
    existing job's ID. The saved binding is never overwritten.

    The provider refusal comes first: without a serving model the answer is
    HTTP 409 ``llm-not-configured`` and no job lands. Once a provider serves,
    HTTP 404 names an absent or unowned novel. Required setup is HTTP 409.
    """
    job = await service.enqueue_consistency(
        novel_id, payload.plan_digest if payload is not None else None
    )
    return ConsistencyAccepted(job_id=job.id)


@router.get(
    "/consistency/{novel_id}/plan",
    response_model=AnalysisPlanRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        409: {
            "model": KnowledgeErrorRead | LlmNotConfiguredBody | PlanRefusalBody,
            "description": (
                "Setup required, no model serves, the prompt cannot render,"
                " or the analysis does not fit the model's context window"
            ),
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The serving profile's key cannot be produced",
        },
    },
)
async def preview_consistency(novel_id: UUID, service: ServiceDep) -> AnalysisPlanRead:
    """The read-only preview of the whole-novel consistency plan.

    Resolves the serving provider, loads the owned novel and its chapters,
    scenes and effective canon, renders the effective prompt and computes the
    plan and its digest. Makes no provider call and writes nothing; raise
    HTTP 404 for an absent or unowned novel, HTTP 409 for provider refusals
    or a budget that leaves no user-text room.
    """
    plan = await service.plan_consistency(novel_id)
    return plan_read(plan)


@router.get(
    "/novels/{novel_id}/findings",
    response_model=list[FindingRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_findings(
    novel_id: UUID,
    service: ServiceDep,
    status: Literal["pending", "acknowledged", "dismissed"] = "pending",
) -> list[FindingRead]:
    """The novel's findings in one review state; pending is the queue.

    Return them oldest first, each with its evidence composed; raise HTTP 404
    for an absent or unowned novel.
    """
    findings = await service.list_findings(novel_id, status)
    return list(findings)


@router.post(
    "/findings/{finding_id}/acknowledge",
    response_model=FindingRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Finding not found"},
        409: {"model": KnowledgeErrorRead, "description": "Finding already reviewed"},
    },
)
async def acknowledge_finding(finding_id: UUID, service: ServiceDep) -> FindingRead:
    """Acknowledge: the finding is consumed — seen, the text stays as it is.

    Return the composed read; raise HTTP 404 for an absent or unowned finding,
    or HTTP 409 for an already reviewed finding.
    """
    finding = await service.acknowledge_finding(finding_id)
    return finding


@router.post(
    "/findings/{finding_id}/dismiss",
    response_model=FindingRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Finding not found"},
        409: {"model": KnowledgeErrorRead, "description": "Finding already reviewed"},
    },
)
async def dismiss_finding(finding_id: UUID, service: ServiceDep) -> FindingRead:
    """Dismiss a finding and return its composed read with status dismissed.

    Raise HTTP 404 for an absent or unowned finding, or HTTP 409 if already reviewed.
    """
    finding = await service.dismiss_finding(finding_id)
    return finding
