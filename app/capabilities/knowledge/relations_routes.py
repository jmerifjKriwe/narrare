"""Relation and merge routes, split out of router.py.
The facade in router.py mounts them in the original order.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.knowledge.deps import ServiceDep  # noqa: TC001
from app.capabilities.knowledge.schemas import (
    EntityInvalidRefusalBody,
    EntityMerge,
    EntityRead,
    KnowledgeCanonConflictRead,
    KnowledgeErrorRead,
    KnowledgeValidationBody,
    RelationCreate,
    RelationPatch,
    RelationRead,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.get(
    "/novels/{novel_id}/relations",
    response_model=list[RelationRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_novel_relations(novel_id: UUID, service: ServiceDep) -> list[RelationRead]:
    """The novel's whole relation set, oldest first — the graph canvas's one
    read call instead of a per-entity fan-out.

    Raise HTTP 404 for an absent or unowned novel.
    """
    relations = await service.novel_relations(novel_id)
    return [RelationRead.model_validate(relation) for relation in relations]


@router.get(
    "/entities/{entity_id}/relations",
    response_model=list[RelationRead],
    responses={404: {"model": KnowledgeErrorRead, "description": "Entity not found"}},
)
async def list_relations(entity_id: UUID, service: ServiceDep) -> list[RelationRead]:
    """The entity's relations, both directions, oldest first.

    Raise HTTP 404 for an absent or unowned entity — another user's rows
    are the same absence, including their edges.
    """
    relations = await service.entity_relations(entity_id)
    return [RelationRead.model_validate(relation) for relation in relations]


@router.post(
    "/entities/{entity_id}/relations",
    response_model=RelationRead,
    status_code=201,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        409: {"model": KnowledgeErrorRead, "description": "This relation exists already"},
        422: {
            "model": (KnowledgeValidationBody | EntityInvalidRefusalBody | KnowledgeErrorRead),
            "description": (
                "A framework field list, a coded relation-type refusal, or a scope refusal"
            ),
        },
    },
)
async def add_relation(
    entity_id: UUID, payload: RelationCreate, service: ServiceDep
) -> RelationRead:
    """Create a directed edge to another entity in a compatible scope.

    Compatible means the same novel, both series canon of one series, or
    a volume entity against canon of its own novel's series (Contract
    2.6). Self-relations are allowed. Raise HTTP 404 when either end is
    absent or unowned, HTTP 422 for a blank or over-long type
    (``entity-invalid``, the create endpoint's own shape) or for a pair
    outside one compatible scope, or HTTP 409 when this exact edge
    carries the type already.
    """
    relation = await service.add_relation(
        entity_id, payload.to_entity_id, payload.relation_type, payload.note
    )
    return RelationRead.model_validate(relation)


@router.patch(
    "/relations/{relation_id}",
    response_model=RelationRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Relation not found"},
        409: {"model": KnowledgeErrorRead, "description": "This relation exists already"},
        422: {
            "model": KnowledgeValidationBody | EntityInvalidRefusalBody,
            "description": "A framework field list or a coded relation-type refusal",
        },
    },
)
async def update_relation(
    relation_id: UUID, payload: RelationPatch, service: ServiceDep
) -> RelationRead:
    """Retype or re-note an edge; the ends are immutable.

    Return the edge; raise HTTP 404 for an absent or unowned edge,
    HTTP 422 for a blank or over-long type (``entity-invalid``, the create
    endpoint's own shape), or HTTP 409 when the new type would duplicate the
    edge's sibling.
    """
    relation = await service.update_relation(relation_id, payload)
    return RelationRead.model_validate(relation)


@router.delete(
    "/relations/{relation_id}",
    status_code=204,
    responses={404: {"model": KnowledgeErrorRead, "description": "Relation not found"}},
)
async def delete_relation(relation_id: UUID, service: ServiceDep) -> None:
    """Delete one edge: exactly the edge.

    Raise HTTP 404 for an absent or unowned edge.
    """
    await service.delete_relation(relation_id)


@router.post(
    "/entities/{entity_id}/merge",
    response_model=EntityRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        409: {
            "model": KnowledgeCanonConflictRead,
            "description": "A canon row another volume still references, or an overlay source",
        },
        422: {
            "model": KnowledgeValidationBody | KnowledgeErrorRead,
            "description": "A framework field list or a merge refusal sentence",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def merge_entity(entity_id: UUID, payload: EntityMerge, service: ServiceDep) -> EntityRead:
    """Fold this entity into another: the target survives, the source is
    deleted, and the source's edges re-point and its fields fold into the
    survivor.

    Return the folded target; raise HTTP 404 if either entity is absent or
    unowned, or HTTP 422 for a self-merge or a target in another novel.
    """
    target = await service.merge_entities(entity_id, payload.target_id)
    return EntityRead.model_validate(target)
