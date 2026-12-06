"""The embedding state read: one user's generation, its stale count, its job.

The one read every surface asks before it offers the re-embed (A5): which
generation serves — the active profile's, the environment's, or none — how
many documents sit outside it, and where the last re-embed job stands. It
reads rows and the environment's *name* only: no provider is built, so the
answer costs a few queries and never loads a model.

The generation is the active profile's id (``active_generation``); ``None``
is the environment's generation — no profile is active, so the documents
that matter are the NULL-stamped ones. Stale is the count outside that
generation, the same NULL-safe comparison the activation answers
(:func:`app.kernel.embeddings.provision.activate`), so the read and the
flip can never disagree about who is stale.
"""

from dataclasses import dataclass
from os import environ
from typing import TYPE_CHECKING, Literal

from sqlalchemy import func, select

from app.kernel.contracts.knowledge import Document
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.jobs.models import Job

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

REEMBED_JOB_KIND = "knowledge-reembed"
"""The job kind that moves a corpus into the active generation (kernel
vocabulary: the settings faces and the knowledge lane both name it)."""


@dataclass(frozen=True)
class EmbeddingJob:
    """The last re-embed job of the kind, as a surface may show it."""

    id: UUID
    status: str
    progress: int | None
    error: str | None
    total_documents: int


@dataclass(frozen=True)
class EmbeddingState:
    """The corpus's position: what serves, what is stale, what is running."""

    source: Literal["profile", "environment", "none"]
    profile_id: UUID | None
    profile_name: str | None
    generation: UUID | None
    stale_documents: int
    total_documents: int
    job: EmbeddingJob | None


def environment_generation_serves() -> bool:
    """Whether the environment names an embedding provider it would serve.

    The presence check without the build: the same variables and gates the
    environment builder reads — a name it knows, and the fake only under its
    development switch — answered as a boolean, so a read that only wants to
    know "who would embed" never constructs a provider (A5). An unknown name
    serves nothing here, exactly as the builder would refuse it.
    """
    # Both imported here: the package's ``__init__`` owns the provider map
    # and the configuration module imports that package, so a module-level
    # import would close the cycle (the builder's own lazy imports).
    from app.kernel.configuration import fakes_allowed
    from app.kernel.embeddings import EMBEDDING_PROVIDERS

    name = environ.get("NARRE_EMBEDDING_PROVIDER", "").strip()
    if not name or name not in EMBEDDING_PROVIDERS:
        return False
    if name == "fake":
        return fakes_allowed()
    return True


async def embedding_state(session: AsyncSession, user_id: UUID) -> EmbeddingState:
    """The user's embedding state: the generation, its stale count, its job.

    One read, four queries: the active profile row, the document totals over
    one grouped count per generation, and the last job of the re-embed kind.
    The profile answers ``source: "profile"``; without one, a named
    environment provider answers ``"environment"`` and nothing at all answers
    ``"none"`` — every profile-stamped document is then stale, because no
    generation covers it anymore.
    """
    profile = await session.scalar(
        select(EmbeddingProfile).where(
            EmbeddingProfile.user_id == user_id, EmbeddingProfile.is_active
        )
    )
    generation = profile.id if profile is not None else None
    counts: dict[UUID | None, int] = dict(
        (
            await session.execute(
                select(Document.embedding_profile_id, func.count())
                .where(Document.user_id == user_id)
                .group_by(Document.embedding_profile_id)
            )
        ).all()
    )
    total = sum(counts.values())
    stale = total - counts.get(generation, 0)
    if profile is not None:
        source: Literal["profile", "environment", "none"] = "profile"
    elif environment_generation_serves():
        source = "environment"
    else:
        source = "none"
    row = await session.scalar(
        select(Job)
        .where(Job.user_id == user_id, Job.kind == REEMBED_JOB_KIND)
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(1)
    )
    job: EmbeddingJob | None = None
    if row is not None:
        stored_total = row.payload.get("total_documents")
        job = EmbeddingJob(
            id=row.id,
            status=row.status,
            progress=row.progress,
            error=row.error,
            total_documents=int(stored_total) if isinstance(stored_total, int) else 0,
        )
    return EmbeddingState(
        source=source,
        profile_id=profile.id if profile is not None else None,
        profile_name=profile.name if profile is not None else None,
        generation=generation,
        stale_documents=stale,
        total_documents=total,
        job=job,
    )
