"""Knowledge logic: ingest a text, search it, extract and review entities.

The router only translates; the unit of work lives here. Extraction is the
one thing this capability does in the background: the request enqueues the
job on its own transaction (D14) and the worker's handler — knowledge's
``jobs.py`` — does the provider call.

The service is a facade over per-seam mixins (documents, enqueues, entities,
relations, findings) composed on the shared base in base.py. Error classes
live in errors.py and the validation helpers in validation.py. This module
re-exports the names routers and tests import from it, so those paths stand
unchanged.
"""

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.documents import MAX_UPLOAD_BYTES, DocumentMixin
from app.capabilities.knowledge.enqueues import EnqueueMixin, job_lane
from app.capabilities.knowledge.entities import EntityMixin
from app.capabilities.knowledge.errors import (
    AlreadyReviewedError,
    BudgetRefusedError,
    CanonConflictError,
    CrossNovelMergeError,
    DocumentTooLargeError,
    DuplicateRelationRowError,
    EmptyDocumentError,
    EntityConflictError,
    FindingAlreadyReviewedError,
    InvalidDemoteTargetError,
    InvalidEntityUpdateError,
    InvalidRelationError,
    InvalidVoiceProfileError,
    NotFoundError,
    NothingStaleError,
    NovelNotFoundError,
    PlanStaleError,
    PromptRefusedError,
    RelationExistsError,
    RelationLimitError,
    RelationScopeError,
    RelationTargetInvalidError,
    SelfMergeError,
)
from app.capabilities.knowledge.findings import FindingMixin
from app.capabilities.knowledge.relations import RelationMixin
from app.capabilities.knowledge.runs import RunMixin
from app.kernel.contracts.models import MAX_RELATIONS

__all__ = [
    "MAX_RELATIONS",
    "MAX_UPLOAD_BYTES",
    "AlreadyReviewedError",
    "BudgetRefusedError",
    "CanonConflictError",
    "CrossNovelMergeError",
    "DocumentTooLargeError",
    "DuplicateRelationRowError",
    "EmptyDocumentError",
    "EntityConflictError",
    "FindingAlreadyReviewedError",
    "InvalidDemoteTargetError",
    "InvalidEntityUpdateError",
    "InvalidRelationError",
    "InvalidVoiceProfileError",
    "KnowledgeService",
    "NotFoundError",
    "NothingStaleError",
    "NovelNotFoundError",
    "PlanStaleError",
    "PromptRefusedError",
    "RelationExistsError",
    "RelationLimitError",
    "RelationScopeError",
    "RelationTargetInvalidError",
    "SelfMergeError",
    "job_lane",
]


class KnowledgeService(
    DocumentMixin,
    EnqueueMixin,
    EntityMixin,
    RelationMixin,
    FindingMixin,
    RunMixin,
    KnowledgeServiceBase,
):
    """Every knowledge write and read, composed from the seam mixins on the shared base."""
