"""Scene routes, split and undo included, split out of router.py.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import (
    DisplacedSceneDetailRead,
    DisplacedSceneRead,
    DisplacedSceneRestore,
    SceneCommentCreate,
    SceneCommentRead,
    SceneCommentUpdate,
    SceneConflictRead,
    SceneCreate,
    SceneDiffRead,
    SceneOrderMismatchRead,
    SceneOrderUpdate,
    SceneRead,
    SceneRecoveryApply,
    SceneRestore,
    SceneSplitCreate,
    SceneSplitRead,
    SceneSplitUndo,
    SceneUpdate,
    SceneVersionCreate,
    SceneVersionDetailRead,
    SceneVersionRead,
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
    "/scenes/{scene_id}/recovery-apply",
    response_model=SceneRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene not found"},
        409: {
            "model": SceneConflictRead,
            "description": (
                "A carried expected_version on the recovery apply moved — another "
                "writer saved the prose first; detail.scene carries the stored copy"
            ),
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def apply_recovery_draft(
    scene_id: UUID, payload: SceneRecoveryApply, service: ServiceDep
) -> SceneRead:
    """Apply the recovery reader's draft over the stored prose.

    Its own endpoint, not an opt-in on the ordinary PUT: the replaced body
    is preserved as a manual version in the same transaction, a carried
    ``expected_version`` that moved answers HTTP 409 with the stored scene
    (``detail.scene``) and writes nothing, and an older server that lacks
    this route answers HTTP 404 before any prose changes. Respond with HTTP
    404 when the scene is absent or unowned.
    """
    return await service.recovery_apply_scene(scene_id, payload)


@router.get(
    "/scenes/{scene_id}/versions",
    response_model=list[SceneVersionRead],
    responses={404: {"model": WritingErrorRead, "description": "Scene not found"}},
)
async def list_scene_versions(scene_id: UUID, service: ServiceDep) -> list[SceneVersionRead]:
    """List an owned scene's version history, newest first, metadata only
    (kind, label, char_count, time, the hash-derived live flag); respond
    with HTTP 404 when the scene is not found."""
    return list(await service.list_scene_versions(scene_id))


@router.post(
    "/scenes/{scene_id}/versions",
    response_model=SceneVersionRead,
    status_code=201,
    responses={404: {"model": WritingErrorRead, "description": "Scene not found"}},
)
async def create_scene_version(
    scene_id: UUID, payload: SceneVersionCreate, service: ServiceDep
) -> SceneVersionRead:
    """Snapshot the live body as a manual version, with an optional label.

    Unchanged text answers the latest row instead of duplicating it.
    Respond with HTTP 404 when the scene is absent or unowned.
    """
    return await service.snapshot_scene(scene_id, payload)


@router.get(
    "/scenes/{scene_id}/versions/{version_id}",
    response_model=SceneVersionDetailRead,
    responses={404: {"model": WritingErrorRead, "description": "Scene or version not found"}},
)
async def get_scene_version(
    scene_id: UUID, version_id: UUID, service: ServiceDep
) -> SceneVersionDetailRead:
    """Return one version's stored text under its scene; respond with
    HTTP 404 when the scene is absent or unowned, or the version is not
    this scene's."""
    return await service.get_scene_version(scene_id, version_id)


@router.get(
    "/scenes/{scene_id}/versions/{version_id}/diff",
    response_model=SceneDiffRead,
    responses={404: {"model": WritingErrorRead, "description": "Scene or version not found"}},
)
async def diff_scene_version(
    scene_id: UUID, version_id: UUID, against: str, service: ServiceDep
) -> SceneDiffRead:
    """Return the derived paragraph diff of one version against another
    version of the same scene or against the saved live body
    (``against=live``; the read never flushes). Respond with HTTP 404
    when the scene is absent or unowned, or either version is not this
    scene's. Over the paragraph cap the answer is the too-large shape
    (no hunks, null counts), never a truncated diff."""
    return await service.diff_scene_versions(scene_id, version_id, against)


@router.post(
    "/scenes/{scene_id}/versions/{version_id}/restore",
    response_model=SceneRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene or version not found"},
        409: {
            "model": SceneConflictRead,
            "description": (
                "A carried expected_version moved -- another writer saved "
                "the prose first; detail.scene carries the stored copy"
            ),
        },
    },
)
async def restore_scene_version(
    scene_id: UUID, version_id: UUID, payload: SceneRestore, service: ServiceDep
) -> SceneRead:
    """Restore one version whole as one edit, answering the live scene.

    A carried ``expected_version`` that moved answers HTTP 409 with the
    stored scene and writes nothing; a version that is not this scene's
    (or another user's) answers HTTP 404. A successful restore writes
    the body, appends a ``restore`` row naming its source, and touches
    no existing row.
    """
    return await service.restore_scene_version(scene_id, version_id, payload)


@router.get(
    "/scenes/{scene_id}/comments",
    response_model=list[SceneCommentRead],
    responses={404: {"model": WritingErrorRead, "description": "Scene not found"}},
)
async def list_scene_comments(scene_id: UUID, service: ServiceDep) -> list[SceneCommentRead]:
    """List an owned scene's comments in creation order, each with both
    state axes and its derived ``scene_moved``; respond with HTTP 404
    when the scene is not found."""
    return list(await service.list_scene_comments(scene_id))


@router.post(
    "/scenes/{scene_id}/comments",
    response_model=SceneCommentRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Scene not found"},
        422: {
            "description": (
                "The passage is not in the saved text, or it is ambiguous "
                "even with the sent context (detail names the candidate "
                "count) -- select more text around the passage"
            )
        },
    },
)
async def create_scene_comment(
    scene_id: UUID, payload: SceneCommentCreate, service: ServiceDep
) -> SceneCommentRead:
    """Create a comment on an owned scene, citing its latest snapshot.

    A passage comment resolves its quote in the cited normal form with
    the sent context as disambiguation inputs; an absent quote is a
    scene-level comment. Respond with HTTP 404 when the scene is absent
    or unowned, or HTTP 422 when the passage is not in the saved text or
    stays ambiguous -- nothing is written then.
    """
    return await service.create_scene_comment(scene_id, payload)


@router.patch(
    "/scenes/{scene_id}/comments/{comment_id}",
    response_model=SceneCommentRead,
    responses={404: {"model": WritingErrorRead, "description": "Scene or comment not found"}},
)
async def update_scene_comment(
    scene_id: UUID,
    comment_id: UUID,
    payload: SceneCommentUpdate,
    service: ServiceDep,
) -> SceneCommentRead:
    """Rewrite a comment's body; its cited anchor never moves. Respond
    with HTTP 404 when the scene or comment is absent, unowned, or the
    comment belongs to another scene."""
    return await service.update_scene_comment(scene_id, comment_id, payload)


@router.delete(
    "/scenes/{scene_id}/comments/{comment_id}",
    status_code=204,
    responses={404: {"model": WritingErrorRead, "description": "Scene or comment not found"}},
)
async def delete_scene_comment(scene_id: UUID, comment_id: UUID, service: ServiceDep) -> None:
    """Delete an owned comment of an owned scene; its cited version
    stands. Respond with HTTP 404 when the scene or comment is absent,
    unowned, or the comment belongs to another scene."""
    await service.delete_scene_comment(scene_id, comment_id)


@router.post(
    "/scenes/{scene_id}/comments/{comment_id}/resolve",
    response_model=SceneCommentRead,
    responses={404: {"model": WritingErrorRead, "description": "Scene or comment not found"}},
)
async def resolve_scene_comment(
    scene_id: UUID, comment_id: UUID, service: ServiceDep
) -> SceneCommentRead:
    """Mark a comment editorially resolved -- only ``state`` flips;
    the anchor verdict stands. Respond with HTTP 404 as the patch door."""
    return await service.set_scene_comment_state(scene_id, comment_id, "resolved")


@router.post(
    "/scenes/{scene_id}/comments/{comment_id}/reopen",
    response_model=SceneCommentRead,
    responses={404: {"model": WritingErrorRead, "description": "Scene or comment not found"}},
)
async def reopen_scene_comment(
    scene_id: UUID, comment_id: UUID, service: ServiceDep
) -> SceneCommentRead:
    """Reopen a resolved comment -- only ``state`` flips back to open.
    Respond with HTTP 404 as the patch door."""
    return await service.set_scene_comment_state(scene_id, comment_id, "open")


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


@router.get(
    "/novels/{novel_id}/displaced-scenes",
    response_model=list[DisplacedSceneRead],
    responses={404: {"model": WritingErrorRead, "description": "Novel not found"}},
)
async def list_displaced_scenes(novel_id: UUID, service: ServiceDep) -> list[DisplacedSceneRead]:
    """List a novel's assigned rescue rows, newest import first (metadata only)."""
    return list(await service.list_displaced_scenes(novel_id))


@router.get(
    "/novels/{novel_id}/displaced-scenes/{version_id}",
    response_model=DisplacedSceneDetailRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel or displaced scene not found"}
    },
)
async def get_displaced_scene(
    novel_id: UUID, version_id: UUID, service: ServiceDep
) -> DisplacedSceneDetailRead:
    """Return one rescue row's metadata and stored text under its novel."""
    return await service.get_displaced_scene(novel_id, version_id)


@router.post(
    "/novels/{novel_id}/displaced-scenes/{version_id}/restore",
    response_model=SceneRead,
    status_code=201,
    responses={
        404: {
            "model": WritingErrorRead,
            "description": "Novel, displaced scene or chapter not found",
        }
    },
)
async def restore_displaced_scene(
    novel_id: UUID,
    version_id: UUID,
    payload: DisplacedSceneRestore,
    service: ServiceDep,
) -> SceneRead:
    """Restore a rescue row as a new scene in a chapter of the same novel."""
    return await service.restore_displaced_scene(novel_id, version_id, payload)
