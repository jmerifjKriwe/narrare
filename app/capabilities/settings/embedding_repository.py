"""The embedding profile repository: the scoped reads the settings writes need.

Every read starts from :meth:`ScopedRepository.query`, so the user scope is the
repository's own and no caller repeats the `user_id` comparison.
"""

from uuid import UUID  # noqa: TC003  the repository's parameter annotation names it

from app.kernel.db.base import ScopedRepository
from app.kernel.embeddings.models import EmbeddingProfile


class EmbeddingProfileRepository(ScopedRepository[EmbeddingProfile]):
    """The user's embedding profiles, through the narrowed base."""

    model = EmbeddingProfile

    async def lock_for_update(self, profile_id: UUID) -> EmbeddingProfile | None:
        """The user's profile under a row lock, refreshed after waiting."""
        return await self.session.scalar(
            self.query()
            .where(EmbeddingProfile.id == profile_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
