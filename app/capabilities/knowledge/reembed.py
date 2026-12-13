"""The reembed-documents job handler, split out of jobs.py: one
transaction (spec section 9 D10).
"""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.prose import owner
from app.capabilities.knowledge.repository import ChunkRepository, DocumentRepository
from app.kernel.embeddings import resolve_embedding_provider
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.errors import NotConfiguredError
from app.kernel.jobs import JobFailed
from app.kernel.llm.resolution import AiDisabled
from app.kernel.secrets import KeyUnavailableError

if TYPE_CHECKING:
    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import ProgressReport


async def _generation_name(session: AsyncSession, user_id: UUID, profile_id: UUID | None) -> str:
    """A generation's name for the failure that names both: the profile's
    own, or the environment's when the generation is the NULL one. A column
    read, so a profile row the session already carries cannot answer from a
    stale snapshot."""
    if profile_id is None:
        return "the environment"
    name = await session.scalar(
        select(EmbeddingProfile.name).where(
            EmbeddingProfile.id == profile_id, EmbeddingProfile.user_id == user_id
        )
    )
    return name or f"profile {profile_id}"


async def reembed_documents(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Move the corpus into the job's generation, one document per commit.

    The payload freezes the target — ``profile_id`` (``null`` is the
    environment's generation) and the ``total_documents`` the percentage
    divides by — and the handler resolves the embedding boundary itself,
    the way a request's dependency would: the job runs outside any request.

    Each round re-reads the active generation from the database *before*
    picking the next stale document, so a profile switched under a running
    job ends it terminally, naming the generation the job was moving to and
    the one the user activated — finishing the walk would stamp half the
    corpus with a generation that no longer serves.

    A stale document's stored chunk texts are embedded with role
    ``passage`` and written back with the new vectors, the new width and
    the new stamp, and that document commits alone (the lane's re-run finds
    the moved documents moved and continues with exactly the rest). An
    embed that raises for reasons no retry can fix is the caller's
    :class:`JobFailed` verdict; everything else propagates and earns the
    lane's one re-run. Progress is ``100 * moved / total``, reported
    through the lane's callback — never this session.
    """
    raw_profile = job.payload.get("profile_id")
    generation = UUID(str(raw_profile)) if raw_profile else None
    documents_total = job.payload.get("total_documents")
    total = int(documents_total) if isinstance(documents_total, int) else 0
    try:
        provider = await resolve_embedding_provider(session, owner(job))
    except NotConfiguredError as error:
        # Deterministic: the profile's snapshot no longer serves — a moved
        # catalog pin, an entry that left the catalog. No retry can fix it,
        # so the job ends terminally naming the problem and the lane's
        # re-run stays unspent.
        raise JobFailed(f"the re-embed cannot serve its model: {error}") from None
    except KeyUnavailableError as error:
        # Equally deterministic: the key tier cannot produce the key.
        raise JobFailed(f"the re-embed cannot read its key: {error}") from None
    if isinstance(provider, AiDisabled):
        # Deterministic and chosen: AI is switched off, so no boundary may
        # serve. The job ends terminally naming it, and the lane's re-run
        # stays unspent.
        raise JobFailed("the re-embed cannot serve its model: AI is switched off")
    if provider is None:
        # Deterministic: no retry serves a boundary that is not there.
        raise JobFailed("no embedding model serves the re-embed; configure one and start it again")
    documents = DocumentRepository(session, owner(job))
    chunks_of = ChunkRepository(session, owner(job))
    moved = 0
    while True:
        active = (
            await session.execute(
                select(EmbeddingProfile.id, EmbeddingProfile.name).where(
                    EmbeddingProfile.user_id == owner(job), EmbeddingProfile.is_active
                )
            )
        ).first()
        active_id = active[0] if active else None
        if active_id != generation:
            was = await _generation_name(session, owner(job), generation)
            now = await _generation_name(session, owner(job), active_id)
            raise JobFailed(
                "the active generation changed while the re-embed ran:"
                f" the job was moving the corpus to {was},"
                f" but {now} is active now; start the re-embed again"
            )
        document = await documents.next_stale(generation)
        if document is None:
            break
        chunks = await chunks_of.of_document(document.id)
        if chunks:
            vectors = await provider.embed([chunk.text for chunk in chunks], role="passage")
            for chunk, vector in zip(chunks, vectors, strict=True):
                chunk.embedding = list(vector)
            document.embedding_width = len(vectors[0])
        document.embedding_profile_id = generation
        moved += 1
        # One document, one commit: what is moved stays moved across a
        # failure and a re-run — the corpus moves in named steps, not all
        # at once, so a large corpus can resume instead of restarting.
        await session.commit()
        # The last increment stays unreported: a switch caught on the next
        # round's re-read fails the row, and a failed row must never read
        # progress 100 — the walk's whole number belongs to the done row
        # only, which the report after the loop writes.
        if total and moved < total:
            await report(round(100 * moved / total))
    await report(100)
    return {"moved": moved, "total_documents": total}
