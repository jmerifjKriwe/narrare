"""Scene-passage persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy import and_, func, select

from app.capabilities.writing.models import ScenePassage
from app.kernel.contracts.models import Chunk, Document
from app.kernel.db.base import ScopedRepository


class ScenePassageRepository(ScopedRepository[ScenePassage]):
    """The scene-to-passage links, scoped to one user.

    The read the dock and the continuation share joins each link to its
    chunk and the chunk's document — text, chunk position and document
    title in one query, the user predicate riding all three rows: a link
    can only name chunks the attach path already proved owned, and the
    read keeps that promise without trusting the stored link.
    """

    model = ScenePassage

    async def for_scene(self, scene_id: UUID) -> Sequence[tuple[ScenePassage, Chunk, Document]]:
        """One scene's passages in attach order, each with its chunk and
        document — the list read and the attach answer's re-read."""
        result = await self.session.execute(
            select(ScenePassage, Chunk, Document)
            .where(self.owned())
            .join(
                Chunk,
                and_(Chunk.id == ScenePassage.chunk_id, Chunk.user_id == self.user_id),
            )
            .join(
                Document,
                and_(Document.id == Chunk.document_id, Document.user_id == self.user_id),
            )
            .where(ScenePassage.scene_id == scene_id)
            .order_by(ScenePassage.position, ScenePassage.created_at, ScenePassage.id)
        )
        return [(link, chunk, document) for link, chunk, document in result.all()]

    async def list_for_scene(self, scene_id: UUID) -> Sequence[ScenePassage]:
        """One scene's link rows alone, in attach order — the duplicate
        copy reads these to re-link the copied scene."""
        result = await self.session.scalars(
            self.query()
            .where(ScenePassage.scene_id == scene_id)
            .order_by(ScenePassage.position, ScenePassage.created_at, ScenePassage.id)
        )
        return result.all()

    async def get(self, scene_id: UUID, passage_id: UUID) -> ScenePassage | None:
        """The one link of this scene, scoped: another scene's link (or
        another user's) answers as absent."""
        return await self.session.scalar(
            self.query().where(ScenePassage.id == passage_id, ScenePassage.scene_id == scene_id)
        )

    async def find(self, scene_id: UUID, chunk_id: UUID) -> ScenePassage | None:
        """The link naming this chunk on this scene, if attached already."""
        return await self.session.scalar(
            self.query().where(ScenePassage.scene_id == scene_id, ScenePassage.chunk_id == chunk_id)
        )

    async def owned_chunk(self, chunk_id: UUID) -> Chunk | None:
        """The chunk row, scoped: a foreign chunk answers as absent, the
        way every scoped read answers."""
        return await self.session.scalar(
            select(Chunk).where(Chunk.id == chunk_id, Chunk.user_id == self.user_id)
        )

    async def next_position(self, scene_id: UUID) -> int:
        """The next attach position for this scene: one past its last
        link, 0 when the scene carries none yet."""
        current = await self.session.scalar(
            select(func.max(ScenePassage.position))
            .where(ScenePassage.scene_id == scene_id)
            .where(self.owned())
        )
        return 0 if current is None else current + 1

    async def create(self, scene_id: UUID, chunk_id: UUID, position: int) -> ScenePassage:
        """Flush a new link without committing; the commit is the caller's."""
        passage = ScenePassage(
            user_id=self.user_id,
            scene_id=scene_id,
            chunk_id=chunk_id,
            position=position,
        )
        self.session.add(passage)
        await self.session.flush()
        return passage

    async def delete(self, passage: ScenePassage) -> None:
        """Mark the supplied link for deletion; the caller commits."""
        await self.session.delete(passage)
