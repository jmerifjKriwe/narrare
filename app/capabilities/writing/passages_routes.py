"""Scene passage routes, split out of router.py: handlers delegating to WritingService.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import ScenePassageCreate, ScenePassageRead, WritingErrorRead

router = APIRouter(prefix="/api/writing", tags=["writing"])


@router.get(
    "/scenes/{scene_id}/passages",
    response_model=list[ScenePassageRead],
    responses={
        404: {"model": WritingErrorRead, "description": "Scene not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_scene_passages(scene_id: UUID, service: ServiceDep) -> list[ScenePassageRead]:
    """Return an owned scene's attached passages in attach order, each with
    its budget verdict; respond with HTTP 404 when the scene is not found."""
    return await service.list_scene_passages(scene_id)


@router.post(
    "/scenes/{scene_id}/passages",
    response_model=ScenePassageRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene or passage not found"},
        409: {
            "model": WritingErrorRead,
            "description": "This passage is already attached to this scene",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def attach_scene_passage(
    scene_id: UUID, payload: ScenePassageCreate, service: ServiceDep
) -> ScenePassageRead:
    """Attach one owned library passage to an owned scene.

    Respond with HTTP 404 ``scene not found`` for an absent or unowned
    scene, HTTP 404 ``passage not found`` for an absent or unowned chunk,
    or HTTP 409 when the chunk is already attached to this scene.
    """
    return await service.attach_scene_passage(scene_id, payload.chunk_id)


@router.delete(
    "/scenes/{scene_id}/passages/{passage_id}",
    status_code=204,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene or passage not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def detach_scene_passage(scene_id: UUID, passage_id: UUID, service: ServiceDep) -> None:
    """Detach one passage from an owned scene: only the link is removed,
    the passage stays in the library.

    Respond with HTTP 404 ``scene not found`` for an absent or unowned
    scene, or HTTP 404 ``passage not found`` for a link that is absent,
    foreign, or belongs to another scene.
    """
    await service.detach_scene_passage(scene_id, passage_id)
