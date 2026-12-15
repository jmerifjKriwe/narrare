"""The KnowledgeService base: session-bound state every mixin shares.

The repository attributes and the owned-novel guard live here so each mixin
module reads as its own seam. `_lock_ends` and `_place_relation` are declared
here and implemented by the relations mixin; the facade's MRO puts the
mixins first, so the stubs never answer.
"""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.errors import NotFoundError
from app.capabilities.knowledge.repository import (
    ChunkRepository,
    ConsistencyFindingRepository,
    DocumentRepository,
    EntityRepository,
    EntitySuggestionRepository,
    RelationRepository,
    RunRepository,
)
from app.kernel.contracts.models import Entity, EntityRelation, Novel
from app.kernel.contracts.voice_profile import VoiceProfileRepository
from app.kernel.embeddings import AiDisabled, EmbeddingProvider  # noqa: TC001
from app.kernel.retrieval import PassageRepository


class KnowledgeServiceBase:
    def __init__(
        self,
        session: AsyncSession,
        user_id: UUID,
        embeddings: EmbeddingProvider | AiDisabled | None,
    ) -> None:
        """Bind knowledge operations to this user's session and embedding provider."""
        self.session = session
        self.user_id = user_id
        self.embeddings = embeddings
        self.documents = DocumentRepository(session, user_id)
        self.chunks = ChunkRepository(session, user_id)
        self.passages = PassageRepository(session, user_id)
        self.entities = EntityRepository(session, user_id)
        self.relations = RelationRepository(session, user_id)
        self.suggestions = EntitySuggestionRepository(session, user_id)
        self.findings = ConsistencyFindingRepository(session, user_id)
        self.voice_profiles = VoiceProfileRepository(session, user_id)
        self.runs = RunRepository(session, user_id)

    async def _own_novel(self, novel_id: UUID, message: str = "novel not found") -> Novel:
        """The novel or NotFoundError — every list below answers per novel.

        Reading the novel through the kernel models is the sanctioned seam:
        novels and chapters are shared domain, whichever capability owns their
        write paths."""
        novel = await self.session.scalar(
            select(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if novel is None:
            raise NotFoundError(message)
        return novel

    async def _lock_ends(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        raise NotImplementedError

    async def _place_relation(
        self,
        entity: Entity,
        to_entity_id: UUID,
        relation_type: str,
        note: str | None,
    ) -> EntityRelation:
        raise NotImplementedError
