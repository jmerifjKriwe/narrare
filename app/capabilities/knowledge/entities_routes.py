"""Entity CRUD routes, split out of router.py.
The facade in router.py mounts them in the original order.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.knowledge.deps import ServiceDep  # noqa: TC001
from app.capabilities.knowledge.schemas import (
    EntityCreate,
    EntityInvalidRefusalBody,
    EntityRead,
    EntityUpdate,
    KnowledgeErrorRead,
    KnowledgeValidationBody,
    NovelNotFoundBody,
    RelationRowRefusalBody,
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
    than twelve relation lines (``relation-limit``), a relation line outside
    the novel (``relation-target-invalid``, naming the row), or a duplicate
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
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def delete_entity(entity_id: UUID, service: ServiceDep) -> None:
    """Delete an entity. Its relations' foreign keys cascade: the edges go
    with the row.

    Raise HTTP 404 for an absent or unowned entity.
    """
    await service.delete_entity(entity_id)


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

    novel_id is copied from the entity and immutable; meta is read-only
    and a user PATCH records origin="user". Raise HTTP 404 for an absent
    or unowned entity, or HTTP 400 for a non-character entity or a
    narrative-extension field on the character subject.
    """
    profile = await service.upsert_voice_profile(entity_id, payload)
    return VoiceProfileRead.model_validate(profile)
