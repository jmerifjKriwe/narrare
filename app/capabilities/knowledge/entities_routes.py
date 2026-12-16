"""Entity CRUD routes, split out of router.py.
The facade in router.py mounts them in the original order.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.knowledge.deps import ServiceDep  # noqa: TC001
from app.capabilities.knowledge.schemas import (
    EntityCreate,
    EntityDemoteRequest,
    EntityInvalidRefusalBody,
    EntityOverrideCreate,
    EntityRead,
    EntityUpdate,
    KnowledgeCanonConflictRead,
    KnowledgeErrorRead,
    KnowledgeValidationBody,
    NovelNotFoundBody,
    RelationRowRefusalBody,
    SeriesEntityCreate,
    VoiceProfileRead,
    VoiceProfileUpdate,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.post(
    "/entities",
    response_model=EntityRead,
    status_code=201,
    responses={
        404: {"model": NovelNotFoundBody, "description": "Novel not found"},
        422: {
            "model": KnowledgeValidationBody | RelationRowRefusalBody | EntityInvalidRefusalBody,
            "description": "A framework field list, or a coded refusal naming its row or field",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def create_entity(payload: EntityCreate, service: ServiceDep) -> EntityRead:
    """Create an entity by hand, with its relation lines, in one transaction.

    Return the entity; raise HTTP 404 for an absent or unowned novel, or
    HTTP 422 for an invalid name, type or label (``entity-invalid``), more
    than twelve relation lines (``relation-limit``), a relation line
    outside the entity's scope (``relation-target-invalid``, naming the
    row), or a duplicate
    line (``relation-duplicate``).
    """
    entity = await service.create_entity(payload)
    return EntityRead.model_validate(entity)


@router.patch(
    "/entities/{entity_id}",
    response_model=EntityRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        422: {
            "model": KnowledgeValidationBody | EntityInvalidRefusalBody,
            "description": "A framework field list or a coded entity-invalid refusal",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def update_entity(entity_id: UUID, payload: EntityUpdate, service: ServiceDep) -> EntityRead:
    """Correct an entity by hand: only the fields the body carries change.

    Return the entity; raise HTTP 404 for an absent or unowned entity, or
    HTTP 422 for an invalid name, type, alias or tag — a null content
    clears the body.
    """
    entity = await service.update_entity(entity_id, payload)
    return EntityRead.model_validate(entity)


@router.delete(
    "/entities/{entity_id}",
    status_code=204,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        409: {
            "model": KnowledgeCanonConflictRead,
            "description": "A series canon row another volume still references",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def delete_entity(entity_id: UUID, service: ServiceDep) -> None:
    """Delete an entity. Its relations' foreign keys cascade: the edges go
    with the row - except a series canon row another volume still
    references, which refuses with the typed 409 naming its blockers.

    Raise HTTP 404 for an absent or unowned entity, or HTTP 409 for a
    referenced series canon row.
    """
    await service.delete_entity(entity_id)


@router.get(
    "/series/{series_id}/entities",
    response_model=list[EntityRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Series not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_series_entities(series_id: UUID, service: ServiceDep) -> list[EntityRead]:
    """All series canon rows of one owned series, name order.

    An owned series with no canon answers an empty list; a series the
    caller does not own answers HTTP 404 - the kernel series read tells
    the two apart.
    """
    entities = await service.list_series_entities(series_id)
    return [EntityRead.model_validate(entity) for entity in entities]


@router.post(
    "/series/{series_id}/entities",
    response_model=EntityRead,
    status_code=201,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Series not found"},
        422: {
            "model": KnowledgeValidationBody | RelationRowRefusalBody | EntityInvalidRefusalBody,
            "description": "A framework field list, or a coded refusal naming its row or field",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def create_series_entity(
    series_id: UUID, payload: SeriesEntityCreate, service: ServiceDep
) -> EntityRead:
    """Create a series canon row by hand, with its relation lines.

    Return the row; raise HTTP 404 for an absent or unowned series, or
    HTTP 422 for an invalid field, a line outside the series' scope, a
    duplicate line, or too many lines - the create-by-hand door's own
    coded shapes.
    """
    entity = await service.create_series_entity(series_id, payload)
    return EntityRead.model_validate(entity)


@router.post(
    "/entities/{entity_id}/promote",
    response_model=EntityRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        409: {
            "model": KnowledgeErrorRead,
            "description": "The entity cannot move into series canon",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def promote_entity(entity_id: UUID, service: ServiceDep) -> EntityRead:
    """Move a volume entity into its novel's series canon.

    Return the row as canon; raise HTTP 404 for an absent or unowned
    entity, or HTTP 409 when the novel stands alone, the row already
    is canon, or the row is an overlay.
    """
    entity = await service.promote_entity(entity_id)
    return EntityRead.model_validate(entity)


@router.post(
    "/entities/{entity_id}/demote",
    response_model=EntityRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        409: {
            "model": KnowledgeErrorRead | KnowledgeCanonConflictRead,
            "description": "Another volume still overrides or links this canon row",
        },
        422: {
            "model": KnowledgeValidationBody | KnowledgeErrorRead,
            "description": "A framework field list, or a demote target outside the series",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def demote_entity(
    entity_id: UUID, payload: EntityDemoteRequest, service: ServiceDep
) -> EntityRead:
    """Move a series canon row into a volume of its series.

    Return the row as a volume entity; raise HTTP 404 for an absent or
    unowned entity, HTTP 409 with its blockers while another volume's
    overlay or edge references it, or HTTP 422 when the target is no
    volume of the series.
    """
    entity = await service.demote_entity(entity_id, payload.target_novel_id)
    return EntityRead.model_validate(entity)


@router.post(
    "/novels/{novel_id}/entities/{canon_entity_id}/override",
    response_model=EntityRead,
    status_code=201,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel or entity not found"},
        409: {
            "model": KnowledgeErrorRead,
            "description": "The novel is not in the canon's series, or already overrides it",
        },
        422: {
            "model": KnowledgeValidationBody | EntityInvalidRefusalBody,
            "description": "A framework field list or a coded entity-invalid refusal",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def create_volume_overlay(
    novel_id: UUID, canon_entity_id: UUID, payload: EntityOverrideCreate, service: ServiceDep
) -> EntityRead:
    """Shadow a series canon row for one volume with its own overlay.

    Return the overlay row; raise HTTP 404 for an absent or unowned
    novel or canon row, or HTTP 409 when the novel is not in the
    canon's series or an overlay already stands there.
    """
    entity = await service.create_volume_overlay(novel_id, canon_entity_id, payload)
    return EntityRead.model_validate(entity)


@router.get(
    "/entities/{entity_id}/voice-profile",
    response_model=VoiceProfileRead,
    responses={
        400: {"model": KnowledgeErrorRead, "description": "Entity is not a character"},
        404: {"model": KnowledgeErrorRead, "description": "Entity or voice profile not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def get_voice_profile(entity_id: UUID, service: ServiceDep) -> VoiceProfileRead:
    """The character's voice profile row.

    Return the row; raise HTTP 404 for an absent or unowned entity or when
    no profile exists yet (the UI renders the blank form), or HTTP 400 for
    a non-character entity (D9).
    """
    profile = await service.get_voice_profile(entity_id)
    return VoiceProfileRead.model_validate(profile)


@router.patch(
    "/entities/{entity_id}/voice-profile",
    response_model=VoiceProfileRead,
    responses={
        400: {
            "model": KnowledgeErrorRead,
            "description": "Non-character entity or a field the character subject may not carry",
        },
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        422: {"model": KnowledgeValidationBody, "description": "A framework field list"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def update_voice_profile(
    entity_id: UUID, payload: VoiceProfileUpdate, service: ServiceDep
) -> VoiceProfileRead:
    """Upsert the character's voice profile from the carried fields.

    novel_id follows the entity's current novel and is null for series
    canon; clients cannot set it. Meta is read-only and a user PATCH
    records origin="user". Raise HTTP 404 for an absent or unowned
    entity, or HTTP 400 for a non-character entity or a
    narrative-extension field on the character subject.
    """
    profile = await service.upsert_voice_profile(entity_id, payload)
    return VoiceProfileRead.model_validate(profile)
