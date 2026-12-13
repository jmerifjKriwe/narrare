"""The EmbeddingService base: session-bound state every mixin shares.

The owned-profile guard and the document count live here so each mixin
module reads as its own seam.
"""

from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.settings.embedding_errors import EmbeddingProfileNotFoundError
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import embedded_documents

ENDPOINT_KIND = "openai-compatible"
"""The one kind a create or a probe may name: an onnx profile is born by
activating a catalog entry, never by the form."""


class EmbeddingServiceBase:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        """Bind profile operations to this user's session."""
        self.session = session
        self.user_id = user_id

    async def _owned(self, profile_id: UUID) -> EmbeddingProfile:
        """The user's profile with this id, or the scoped absence."""
        profile = await self.session.scalar(
            select(EmbeddingProfile).where(
                EmbeddingProfile.id == profile_id, EmbeddingProfile.user_id == self.user_id
            )
        )
        if profile is None:
            raise EmbeddingProfileNotFoundError(f"no embedding profile {profile_id}")
        return profile

    async def _document_count(self, profile_id: UUID) -> int:
        """The user's documents that embed with this profile — the guards' count."""
        return await embedded_documents(self.session, self.user_id, profile_id)
