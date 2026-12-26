"""Knowledge documents seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.chunking import chunk_text
from app.capabilities.knowledge.errors import (
    DocumentTooLargeError,
    EmptyDocumentError,
    NotFoundError,
    NothingStaleError,
)
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import Chunk, Document, User
from app.kernel.embeddings import active_generation, require_embedding_provider
from app.kernel.embeddings.state import REEMBED_JOB_KIND, EmbeddingState
from app.kernel.embeddings.state import embedding_state as read_embedding_state
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.jobs import Job, enqueue_once
from app.kernel.retrieval import EmbeddingMismatchError, Passage

MAX_UPLOAD_BYTES = 1_000_000
"""One document, at most. Ingestion embeds in-request; an unbounded upload would
hold the worker and, with a paid provider, bill without limit."""


class DocumentMixin(KnowledgeServiceBase):
    async def list_documents(self) -> list[tuple[Document, int]]:
        """The documents, newest first, each paired with its passage count
        from one grouped query — the list states size and count without a
        query per row."""
        documents = await self.documents.list()
        counts = await self.chunks.count_chunks([document.id for document in documents])
        return [(document, counts.get(document.id, 0)) for document in documents]

    async def chunk_count(self, document_id: UUID) -> int:
        """One document's passage count — the upload response's answer, the
        same grouped count the list runs for every row at once."""
        counts = await self.chunks.count_chunks([document_id])
        return counts.get(document_id, 0)

    async def ingest(self, title: str, text: str) -> Document:
        # Second defense for direct callers: the upload route bounds its read
        # at MAX_UPLOAD_BYTES + 1 and refuses before decoding; this check covers
        # a string reaching the service without that door.
        byte_size = len(text.encode("utf-8"))
        if byte_size > MAX_UPLOAD_BYTES:
            raise DocumentTooLargeError
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        chunks = chunk_text(text)
        if not chunks:
            raise EmptyDocumentError
        embeddings = require_embedding_provider(self.embeddings)
        # The pairing rule: the generation is read once, BEFORE the vectors
        # are made, and the width guard and the stamp use exactly that read.
        # The stamp pairs with the vectors' maker — a profile activated
        # while embed() runs cannot stamp A-vectors with B's generation.
        generation = await active_generation(self.session, self.user_id)
        vectors = await embeddings.embed(chunks)
        width = len(vectors[0])
        stored = await self.passages.stored_width(generation)
        if stored is not None and stored != width:
            raise EmbeddingMismatchError(stored, width)
        document = await self.documents.create(title, width, byte_size, generation)
        await self.chunks.create_many(document.id, chunks, vectors)
        await self.session.commit()
        return document

    async def delete_document(self, document_id: UUID) -> None:
        """Delete a document: the row goes, and its passages go with it.

        The chunks' foreign key cascades, so a wrong upload leaves no
        residue — the text cannot answer a search again (D4's hard delete,
        the export the safety net).

        Commit the deletion; raise NotFoundError for an absent or unowned
        document.
        """
        document = await self.documents.get(document_id)
        if document is None:
            raise NotFoundError("document not found")
        await self.documents.delete(document)
        await self.session.commit()

    async def list_document_chunks(self, document_id: UUID) -> Sequence[Chunk]:
        """One owned document's passages in position (reading) order.

        The ownership gate is the document read itself: a foreign or
        unknown document answers NotFoundError, never an empty list
        another user's passages could hide behind. Raise NotFoundError
        for an absent or unowned document.
        """
        if await self.documents.get(document_id) is None:
            raise NotFoundError("document not found")
        return await self.chunks.of_document(document_id)

    async def search(self, query: str, limit: int) -> Sequence[Passage]:
        embeddings = require_embedding_provider(self.embeddings)
        # The pairing rule, as ingest's: one generation read before the
        # query vector exists, and that same id decides the corpus searched.
        generation = await active_generation(self.session, self.user_id)
        [vector] = await embeddings.embed([query], role="query")
        return await self.passages.search(vector, limit, generation)

    async def embedding_state(self) -> EmbeddingState:
        """The corpus's position: which generation serves, what is stale,
        what the last re-embed job did. The kernel's read — no provider is
        built, so the answer costs a few queries and never loads a model."""
        return await read_embedding_state(self.session, self.user_id)

    async def enqueue_reembed(self) -> Job:
        """Enqueue the job that moves the corpus into the active generation.

        Nothing more (D14): the request computes the stale count, refuses a
        whole corpus, and enqueues once under the user's lane. The payload
        freezes the generation the job moves *to* — ``profile_id`` and the
        ``total_documents`` the progress percentage divides by — so a
        profile switched mid-job is the handler's re-read verdict, not this
        payload's drift. One job runs per user (subjects empty, the lane is
        the user's own), and ``enqueue_once`` commits either way. The
        embedding boundary reads first, exactly as ingest's and search's
        doors do: a switched-off user is refused here, so no job lands in a
        lane it cannot survive.

        Commit and return the job. Raise SetupRequiredError if the user is
        missing, NotConfiguredError when no embedding boundary serves at
        all — or when the user's own switch stands, carrying
        :attr:`ErrorCode.AI_DISABLED` — or NothingStaleError when nothing
        is stale.
        """
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        require_embedding_provider(self.embeddings)
        state = await read_embedding_state(self.session, self.user_id)
        if state.source == "none":
            # No boundary serves the move — the refusal the upload answers
            # too, before the lane ever sees the row.
            raise NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED)
        if state.stale_documents == 0:
            raise NothingStaleError
        return await enqueue_once(
            self.session,
            self.user_id,
            REEMBED_JOB_KIND,
            {
                "profile_id": str(state.generation) if state.generation else None,
                "total_documents": state.stale_documents,
            },
            lane=f"knowledge-reembed:{self.user_id}",
            subjects={},
        )
