"""Proposal routes, split out of router.py.

The facade in router.py mounts them after the continuation routes; paths,
tags and order are this module's own (the contract is new). Every handler
parses and delegates to WritingService immediately — no logic here.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import (
    CodedErrorRead,
    HunkAlreadyDecidedRead,
    ProposalCreate,
    ProposalCreateResult,
    ProposalRead,
    ProposalStaleRead,
    SceneConflictRead,
    SceneRead,
    WritingErrorRead,
)

router = APIRouter(prefix="/api/writing", tags=["writing"])

_NOT_FOUND = {"model": WritingErrorRead, "description": "Novel, scene, proposal or hunk not found"}


@router.post(
    "/novels/{novel_id}/scenes/{scene_id}/proposals",
    response_model=ProposalCreateResult,
    status_code=201,
    responses={
        404: _NOT_FOUND,
        409: {
            "model": SceneConflictRead | WritingErrorRead | CodedErrorRead,
            "description": (
                "Three coded/plain refusals share this status: a moved stamp "
                "(scene_conflict, detail.scene carries the stored copy); a "
                "passage that does not resolve to exactly one place in the "
                "scene body (plain detail sentence, no generation run); and "
                "no provider serving or AI switched off (coded "
                "llm-not-configured / ai-disabled)."
            ),
        },
        502: {
            "model": CodedErrorRead,
            "description": "The rewrite provider died or refused mid-answer (provider-error)",
        },
        503: {
            "model": CodedErrorRead,
            "description": (
                "The saved provider key cannot be retrieved "
                "(key-unavailable); no call ran and nothing was booked"
            ),
        },
    },
)
async def create_proposal(
    novel_id: UUID, scene_id: UUID, payload: ProposalCreate, service: ServiceDep
) -> ProposalCreateResult:
    """Generate a rewrite proposal over a passage and store its hunks.

    The body carries the canonical selection text, the optional instruction
    and the flush-first ``expected_version`` stamp. Responds 201 with the
    stored proposal — or ``proposal: null`` when the generation returned
    the passage unchanged (no hunks, nothing stored). HTTP 404 when the
    novel or scene is absent or unowned (or the scene is not the novel's),
    HTTP 409 when the stamp moved or the passage does not resolve to
    exactly one occurrence, the coded 409 when no provider serves, and
    the coded 503 when the saved provider key cannot be retrieved.
    """
    proposal = await service.create_proposal(novel_id, scene_id, payload)
    return ProposalCreateResult(proposal=proposal)


@router.get(
    "/novels/{novel_id}/scenes/{scene_id}/proposals",
    response_model=list[ProposalRead],
    responses={404: _NOT_FOUND},
)
async def list_proposals(
    novel_id: UUID,
    scene_id: UUID,
    service: ServiceDep,
    status: Literal["pending", "partially_applied", "applied", "discarded", "stale"] = "pending",
) -> list[ProposalRead]:
    """One scene's proposals in the requested state (default ``pending``), hunks included."""
    proposals = await service.list_proposals(novel_id, scene_id, status)
    return list(proposals)


@router.post(
    "/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept",
    response_model=SceneRead,
    responses={
        404: _NOT_FOUND,
        409: {
            "model": ProposalStaleRead | HunkAlreadyDecidedRead,
            "description": (
                "Two coded refusals share this status: the proposal is stale "
                "(proposal-stale — recorded stale, no scene text written, "
                "detail.scene carries the stored scene), or the hunk was "
                "already decided (hunk_already_decided — exactly-once)."
            ),
        },
    },
)
async def accept_proposal_hunk(
    novel_id: UUID, scene_id: UUID, proposal_id: UUID, hunk_id: UUID, service: ServiceDep
) -> SceneRead:
    """Accept one pending hunk: apply it to the scene under the proposal's stamp.

    The request carries no client stamp — the server compares the
    proposal's stored stamp and writes through the scene's own
    compare-and-swap. Responds with the updated scene read (new body and
    stamp). A decided hunk refuses 409 ``hunk_already_decided``; a stale
    proposal refuses 409 ``proposal-stale`` and changes no prose.
    """
    return await service.accept_hunk(novel_id, scene_id, proposal_id, hunk_id)


@router.post(
    "/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/discard",
    response_model=ProposalRead,
    responses={
        404: _NOT_FOUND,
        409: {
            "model": HunkAlreadyDecidedRead,
            "description": "This hunk was already accepted or discarded — review is exactly-once",
        },
    },
)
async def discard_proposal_hunk(
    novel_id: UUID, scene_id: UUID, proposal_id: UUID, hunk_id: UUID, service: ServiceDep
) -> ProposalRead:
    """Discard one pending hunk and return the proposal with its recomputed status.

    A decided hunk refuses 409 ``hunk_already_decided``, the same rule as
    accept. Discard writes no scene text, so it stays allowed on a stale
    proposal.
    """
    return await service.discard_hunk(novel_id, scene_id, proposal_id, hunk_id)


@router.post(
    "/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/discard",
    response_model=ProposalRead,
    responses={404: _NOT_FOUND},
)
async def discard_proposal(
    novel_id: UUID, scene_id: UUID, proposal_id: UUID, service: ServiceDep
) -> ProposalRead:
    """Discard the whole proposal: every pending hunk discarded at once.

    Housekeeping only — no scene text moves. The proposal lands ``applied``
    when at least one hunk was accepted, else ``discarded``.
    """
    return await service.discard_proposal(novel_id, scene_id, proposal_id)
