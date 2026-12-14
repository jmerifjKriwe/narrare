"""Passage retrieval: the query knowledge writes and chat reads.

One implementation, in the kernel, because two capabilities need it and may not
import each other (D13). The user scope comes from the repository base, so the
kernel query is as narrow as any capability-owned one.

The width guard lives here too, because it is the one rule that makes a mixed
schema safe: vectors from two embedding models are not comparable, so a corpus
stays at the width it was embedded at, and a model switch is a refusal that
names the fix instead of silently degraded search results.
"""

from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from typing import Any
from uuid import UUID  # noqa: TC003

from sqlalchemy import select

from app.kernel.contracts.models import Chunk, Document
from app.kernel.db.base import ScopedRepository
from app.kernel.errors import CodedError, ErrorCode, coded


class EmbeddingMismatchError(CodedError):
    """The configured model answers at another width than the stored corpus."""

    status = 409
    code = ErrorCode.EMBEDDING_MISMATCH

    def __init__(self, stored: int, found: int) -> None:
        self.stored = stored
        self.found = found
        super().__init__(
            f"this generation's corpus was embedded at width {stored},"
            f" the active model answers at {found};"
            " re-embed the corpus — POST /api/knowledge/reembed runs the move"
            " as a job; re-uploading a document does not re-embed the corpus"
        )

    def payload(self) -> dict[str, object]:
        return coded(self.code, stored=self.stored, found=self.found)


@dataclass(frozen=True)
class Passage:
    """A retrieved chunk with the document it belongs to and its score."""

    chunk_id: UUID
    document_id: UUID
    document_title: str
    text: str
    score: float


class PassageRepository(ScopedRepository[Chunk]):
    model = Chunk

    @staticmethod
    def _of_generation(generation: UUID | None) -> Any:
        """The NULL-safe generation predicate: the profile's rows, or the
        environment's NULL-stamped ones when no profile is active. ``Any``
        because SQLAlchemy's expression typing is invisible to pyright here
        (library types are off), the same concession ``owned()`` makes."""
        return Document.embedding_profile_id.is_not_distinct_from(generation)

    async def stored_width(self, generation: UUID | None) -> int | None:
        """The width the generation's own corpus was embedded at; None when
        that generation holds no document. The filter comes first: another
        generation's width is another model's business and must not answer
        for this one."""
        result = await self.session.scalars(
            select(Document.embedding_width)
            .where(Document.user_id == self.user_id, self._of_generation(generation))
            .order_by(Document.created_at)
            .limit(1)
        )
        widths = result.all()
        return widths[0] if widths else None

    async def search(
        self, vector: Sequence[float], limit: int, generation: UUID | None
    ) -> list[Passage]:
        """Nearest passages of one generation by cosine distance, scoped to
        the requesting user.

        The generation filter stands before everything: the width guard
        compares the query against this generation's stored width only, and
        the rows come from this generation only — two profiles of one width
        must not mix because their widths happen to agree. The joined
        document carries its own user scope, so both user-owned sides of
        the join are narrowed independently. The ordering happens in the
        database, where the vector lives; this method names the distance
        once so the score cannot drift from the order.
        """
        stored = await self.stored_width(generation)
        if stored is not None and stored != len(vector):
            raise EmbeddingMismatchError(stored, len(vector))
        distance = Chunk.embedding.cosine_distance(list(vector)).label("distance")
        statement = (
            self.query()
            .add_columns(Document.title, distance)
            .join(Document, Document.id == Chunk.document_id)
            .where(Document.user_id == self.user_id, self._of_generation(generation))
            .order_by(distance)
            .limit(limit)
        )
        result = await self.session.execute(statement)
        return [
            Passage(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                text=chunk.text,
                score=1.0 - score,
            )
            for chunk, title, score in result.all()
        ]
