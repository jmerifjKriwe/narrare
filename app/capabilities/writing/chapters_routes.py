"""Chapter routes, split out of router.py: handlers delegating to WritingService.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import (
    ChapterCreate,
    ChapterOrderUpdate,
    ChapterRead,
    ChapterUpdate,
    OrderMismatchRead,
    WritingErrorRead,
)

router = APIRouter(prefix="/api/writing", tags=["writing"])


@router.get(
    "/novels/{novel_id}/chapters",
    response_model=list[ChapterRead],
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_chapters(novel_id: UUID, service: ServiceDep) -> list[ChapterRead]:
    """List chapters of an owned novel; respond with HTTP 404 when it is not found."""
    chapters = await service.list_chapters(novel_id)
    return list(chapters)


@router.post(
    "/novels/{novel_id}/chapters",
    response_model=ChapterRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        409: {"model": WritingErrorRead, "description": "Setup required"},
    },
)
async def create_chapter(
    novel_id: UUID, payload: ChapterCreate, service: ServiceDep
) -> ChapterRead:
    """Create a chapter; return HTTP 404 for a missing novel or HTTP 409 if setup is required."""
    chapter = await service.create_chapter(novel_id, payload.title)
    return ChapterRead.model_validate(chapter)


@router.put(
    "/novels/{novel_id}/chapter-order",
    status_code=204,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        409: {
            "model": OrderMismatchRead,
            "description": "The body is not the book's current whole of chapter ids",
        },
    },
)
async def reorder_chapters(
    novel_id: UUID, payload: ChapterOrderUpdate, service: ServiceDep
) -> None:
    """Rewrite an owned novel's chapter order as one whole.

    The body carries every chapter of the novel in its new order. Respond
    with HTTP 204, HTTP 404 for an absent or unowned novel, or HTTP 409
    when the body is not the book's current whole — a chapter added or
    deleted in a second tab, or an id repeated — with
    ``detail.chapter_ids`` holding the stored ids in their position order:
    the arrangement the client reverts to.
    """
    await service.reorder_chapters(novel_id, payload.chapter_ids)


@router.get(
    "/chapters/{chapter_id}",
    response_model=ChapterRead,
    responses={404: {"model": WritingErrorRead, "description": "Chapter not found"}},
)
async def get_chapter(chapter_id: UUID, service: ServiceDep) -> ChapterRead:
    """Return an owned chapter with its scene-derived counts; respond with
    HTTP 404 when it is not found."""
    return await service.read_chapter(chapter_id)


@router.put(
    "/chapters/{chapter_id}",
    response_model=ChapterRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Chapter not found"},
        422: {"model": WritingErrorRead, "description": "A word goal outside the bounds, named"},
    },
)
async def update_chapter(
    chapter_id: UUID, payload: ChapterUpdate, service: ServiceDep
) -> ChapterRead:
    """Update an owned chapter's title and word goal (its prose lives on
    scenes now); respond with HTTP 404 when it is not found, or HTTP 422
    naming the field for a goal outside the shared word-goal bounds."""
    return await service.update_chapter(chapter_id, payload)


@router.delete(
    "/chapters/{chapter_id}",
    status_code=204,
    responses={404: {"model": WritingErrorRead, "description": "Chapter not found"}},
)
async def delete_chapter(chapter_id: UUID, service: ServiceDep) -> None:
    """Delete an owned chapter; the survivors close the gap, renumbered
    contiguously in the same transaction, and the novel's timestamp
    advances. The chapter's pending suggestions go with it; the novel's
    findings stay.

    Raise HTTP 404 for an absent or unowned chapter.
    """
    await service.delete_chapter(chapter_id)
