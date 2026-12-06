"""The profile's provision: the snapshot's hash, the create, the activation.

Small, deliberate moves over :class:`~app.kernel.embeddings.models.EmbeddingProfile`
that the settings service (the surfaces) and the resolver (the read side)
share. Nothing here commits: a caller keeps its transaction — the activation
is one transaction's flip, the create is one request's write, and a refusal
anywhere along the way must leave the stored rows untouched.

``configuration_hash`` is the snapshot's fingerprint (build fact 2): sha256
over kind, model, model revision, dimensions, normalisation, prefix rules
and language range — the fields whose change means "another model, another
generation". The endpoint, the key and the batch size are deliberately
outside it: a rotated key or a tuned batch does not change a vector, so it
must not mint a new profile.
"""

import hashlib
import json
from typing import TYPE_CHECKING

from sqlalchemy import func, select, update

from app.kernel.contracts.knowledge import Document
from app.kernel.embeddings.models import EmbeddingProfile

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


def configuration_hash(
    *,
    kind: str,
    model: str,
    model_revision: str | None,
    dimensions: int | None,
    normalisation: str,
    prefix_rules: str,
    language_range: str,
) -> str:
    """The snapshot's sha256, over the canonical JSON of the named fields.

    The field order is the amendment's — kind, model, model revision,
    dimensions, normalisation, prefix rules, language range — and the JSON
    is compact, so the same configuration always hashes the same bytes and
    two rows of one entry collide into one profile. ``None`` hashes as
    ``null``: an endpoint profile without a reported revision is as much a
    snapshot as an onnx row with its pin.
    """
    canonical = json.dumps(
        {
            "kind": kind,
            "model": model,
            "model_revision": model_revision,
            "dimensions": dimensions,
            "normalisation": normalisation,
            "prefix_rules": prefix_rules,
            "language_range": language_range,
        },
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def create_profile(
    session: AsyncSession, user_id: UUID, values: dict[str, object]
) -> EmbeddingProfile:
    """The user's new profile row, flushed but not committed.

    ``values`` carries the column values the caller means to store; the
    hash is computed here from exactly the hashed fields, so a caller
    cannot mint a row whose fingerprint disagrees with its columns. The
    caller keeps the transaction — the settings service commits, the
    catalogue activation commits with the switch.
    """
    fields = dict(values)
    digest = configuration_hash(
        kind=str(fields["kind"]),
        model=str(fields["model"]),
        model_revision=fields.get("model_revision"),  # type: ignore[arg-type]
        dimensions=fields.get("dimensions"),  # type: ignore[arg-type]
        normalisation=str(fields.get("normalisation", "")),
        prefix_rules=str(fields.get("prefix_rules", "")),
        language_range=str(fields.get("language_range", "")),
    )
    profile = EmbeddingProfile(user_id=user_id, configuration_hash=digest, **fields)  # type: ignore[arg-type]
    session.add(profile)
    await session.flush()
    return profile


async def profile_for_hash(
    session: AsyncSession, user_id: UUID, digest: str
) -> EmbeddingProfile | None:
    """The user's profile with this exact snapshot fingerprint, or ``None``.

    The catalogue activation's reuse lookup (A3): an entry whose snapshot
    hash matches an existing row reuses that row instead of minting a
    duplicate. The hash covers the hashed fields only, so a renamed or
    re-keyed profile of the same configuration is still found — and a
    moved catalog pin hashes differently, by design, because it is another
    snapshot.
    """
    return await session.scalar(
        select(EmbeddingProfile).where(
            EmbeddingProfile.user_id == user_id,
            EmbeddingProfile.configuration_hash == digest,
        )
    )


async def activate(session: AsyncSession, user_id: UUID, profile: EmbeddingProfile) -> int:
    """Flip the user's active row to ``profile``; answer the stale count.

    Old-false before new-true, so the partial unique index never sees two
    active rows; the whole move stays inside the caller's transaction, and
    the answer is the count of the user's documents outside the new
    generation — every NULL (environment-embedded) row and every row of
    another profile. The caller commits; nothing here does.
    """
    await session.execute(
        update(EmbeddingProfile)
        .where(EmbeddingProfile.user_id == user_id, EmbeddingProfile.id != profile.id)
        .values(is_active=False)
    )
    profile.is_active = True
    stale: int | None = await session.scalar(
        select(func.count())
        .select_from(Document)
        .where(
            Document.user_id == user_id,
            Document.embedding_profile_id.is_distinct_from(profile.id),
        )
    )
    return stale or 0


async def active_generation(session: AsyncSession, user_id: UUID) -> UUID | None:
    """The active profile's id — the generation retrieval filters by.

    ``None`` is the environment's generation: no profile is active, so the
    documents that matter are the NULL-stamped ones.
    """
    return await session.scalar(
        select(EmbeddingProfile.id).where(
            EmbeddingProfile.user_id == user_id, EmbeddingProfile.is_active
        )
    )
