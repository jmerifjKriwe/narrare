"""Knowledge runs routes (contract 2.1): the read half of the uniform run —
list a novel's runs and read one run with its usage record. Delegates
immediately; absence answers through the central error handler as a plain
404, exactly like the findings read.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter, Query

from app.capabilities.knowledge.deps import ServiceDep  # noqa: TC001
from app.capabilities.knowledge.schemas import (
    KnowledgeErrorRead,
    RunDetailRead,
    RunRead,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.get(
    "/novels/{novel_id}/runs",
    response_model=list[RunRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_runs(
    novel_id: UUID,
    service: ServiceDep,
    analysis: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[RunRead]:
    """The novel's runs, newest first. Raise HTTP 404 for an absent or
    unowned novel; a limit above the cap is a 422, never a clamp."""
    runs = await service.list_runs(novel_id, analysis, limit)
    return list(runs)


@router.get(
    "/runs/{run_id}",
    response_model=RunDetailRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Run not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def get_run(run_id: UUID, service: ServiceDep) -> RunDetailRead:
    """One run with its usage record, source metadata, calls and findings
    references. Raise HTTP 404 for an absent or unowned run."""
    return await service.get_run(run_id)
