"""Scene routes, split and undo included, split out of router.py.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import (
    SceneConflictRead,
    SceneCreate,
    SceneOrderMismatchRead,
    SceneOrderUpdate,
    SceneRead,
    SceneSplitCreate,
    SceneSplitRead,
    SceneSplitUndo,
    SceneUpdate,
    WritingErrorRead,
)

router = APIRouter(prefix="/api/writing", tags=["writing"])


@router.get(
    "/chapters/{chapter_id}/scenes",
    response_model=list[SceneRead],
    responses={
        404: {"model": WritingErrorRead, "description": "Chapter not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_scenes(chapter_id: UUID, service: ServiceDep) -> list[SceneRead]:
    """List an owned chapter's scenes in position order, each with its derived
    word count; respond with HTTP 404 when the chapter is not found."""
    scenes = await service.list_scenes(chapter_id)
    return list(scenes)


@router.post(
    "/chapters/{chapter_id}/scenes",
    response_model=SceneRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Chapter not found"},
        409: {"model": WritingErrorRead, "description": "Setup required"},
    },
)
async def create_scene(chapter_id: UUID, payload: SceneCreate, service: ServiceDep) -> SceneRead:
    """Create a scene under an owned chapter; return HTTP 404 for a missing
    chapter or HTTP 409 if setup is required."""
    return await service.create_scene(chapter_id, payload)


@router.put(
    "/chapters/{chapter_id}/scene-order",
    status_code=204,
    responses={
        404: {"model": WritingErrorRead, "description": "Chapter not found"},
        409: {
            "model": SceneOrderMismatchRead,
            "description": "The body is not the chapter's current whole of scene ids",
        },
    },
)
async def reorder_scenes(chapter_id: UUID, payload: SceneOrderUpdate, service: ServiceDep) -> None:
    """Rewrite an owned chapter's scene order as one whole.

    The body carries every scene of the chapter in its new order. Respond
    with HTTP 204, HTTP 404 for an absent or unowned chapter, or HTTP 409
    when the body is not the chapter's current whole — a scene added or
    deleted in a second tab, or an id repeated — with ``detail.scene_ids``
    holding the stored ids in their position order: the arrangement the
    client reverts to.
    """
    await service.reorder_scenes(chapter_id, payload.ids)


@router.get(
    "/scenes/{scene_id}",
    response_model=SceneRead,
    responses={404: {"model": WritingErrorRead, "description": "Scene not found"}},
)
async def get_scene(scene_id: UUID, service: ServiceDep) -> SceneRead:
    """Return an owned scene with its derived word count; respond with HTTP
    404 when it is not found."""
    return await service.read_scene(scene_id)


@router.put(
    "/scenes/{scene_id}",
    response_model=SceneRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene not found"},
        409: {
            "model": SceneConflictRead,
            "description": (
                "A carried expected_version on a body write moved — another "
                "writer saved the prose first; detail.scene carries the copy"
            ),
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def update_scene(scene_id: UUID, payload: SceneUpdate, service: ServiceDep) -> SceneRead:
    """Update an owned scene: only the fields the body carries change.

    Respond with HTTP 404 when it is not found, or HTTP 422 for an over-long
    title or label. A carried ``expected_version`` on a body write that moved
    answers with HTTP 409 and the stored scene (``detail.scene``): the stale
    body write is refused, never silently landed. A metadata write ignores
    the stamp. Absent is the explicit overwrite.
    """
    return await service.update_scene(scene_id, payload)


@router.post(
    "/scenes/{scene_id}/split",
    response_model=SceneSplitRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene not found"},
        409: {
            "model": SceneConflictRead,
            "description": (
                "A carried expected_version moved — another writer saved the "
                "prose first; detail.scene carries the stored copy"
            ),
        },
    },
)
async def split_scene(
    scene_id: UUID, payload: SceneSplitCreate, service: ServiceDep
) -> SceneSplitRead:
    """Split an owned scene into two at the writer's chosen line, atomically.

    The old scene keeps its title and labels and takes ``before``; a new
    scene with the requested title and empty labels takes ``after`` and sits
    directly after it, the chapter renumbered in the same transaction.
    Respond with HTTP 404 when the scene is absent or unowned, or HTTP 409
    with the stored scene (``detail.scene``) when a carried
    ``expected_version`` moved — the stale split writes nothing.
    """
    scene, created = await service.split_scene(scene_id, payload)
    return SceneSplitRead(scene=scene, created=created)


@router.post(
    "/scenes/{scene_id}/split/undo",
    response_model=SceneRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene not found"},
        409: {
            "model": SceneConflictRead,
            "description": (
                "A carried version moved, or the next scene is no longer the "
                "immediate successor; detail.scene carries the stored copy"
            ),
        },
    },
)
async def undo_scene_split(
    scene_id: UUID, payload: SceneSplitUndo, service: ServiceDep
) -> SceneRead:
    """Undo one split: restore the original body and remove the new scene.

    ``next_scene_id`` must still be the old scene's immediate successor; the
    delete, the survivors' renumber and the activity delta are one
    transaction. Respond with HTTP 404 when the scene is absent or unowned,
    or HTTP 409 with the stored scene (``detail.scene``) when either carried
    stamp moved or the next scene is no longer adjacent — nothing is written.
    """
    return await service.undo_scene_split(scene_id, payload)


@router.delete(
    "/scenes/{scene_id}",
    status_code=204,
    responses={404: {"model": WritingErrorRead, "description": "Scene not found"}},
)
async def delete_scene(scene_id: UUID, service: ServiceDep) -> None:
    """Delete an owned scene; the survivors close the gap, renumbered
    contiguously in the same transaction, and the novel's timestamp
    advances. Always allowed — an empty chapter is a real state (D16).

    Raise HTTP 404 for an absent or unowned scene.
    """
    await service.delete_scene(scene_id)
