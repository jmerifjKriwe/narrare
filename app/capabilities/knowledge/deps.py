"""Knowledge dependency factories, split out of router.py: the session-
and user-bound service providers the route modules' `Depends` aliases
read (plain and embedding-bound).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.knowledge.service import KnowledgeService
from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session
from app.kernel.embeddings import AiDisabled, EmbeddingProvider, get_embedding_provider

SessionDep = Annotated[AsyncSession, Depends(get_session)]


UserDep = Annotated[UUID, Depends(current_user_id)]


EmbeddingsDep = Annotated[EmbeddingProvider | AiDisabled | None, Depends(get_embedding_provider)]


def _service(session: SessionDep, user_id: UserDep) -> KnowledgeService:
    """The service for the routes that never embed: no provider is resolved,
    so a broken active profile (a moved pin, a lost key) cannot block the
    reads, the deletion, the entity CRUD — or the embedding state read, the
    one read the settings screen shows the problem through. An embedding
    operation on such a service refuses through
    ``require_embedding_provider``'s coded problem, should one ever run."""
    return KnowledgeService(session, user_id, None)


ServiceDep = Annotated[KnowledgeService, Depends(_service)]


def _embedding_service(
    session: SessionDep, user_id: UserDep, embeddings: EmbeddingsDep
) -> KnowledgeService:
    """The service for the two routes that embed — upload and search. The
    provider resolution rides the dependency door, whose coded 409/503 is
    the answer when the active profile cannot serve."""
    return KnowledgeService(session, user_id, embeddings)


EmbeddingServiceDep = Annotated[KnowledgeService, Depends(_embedding_service)]
