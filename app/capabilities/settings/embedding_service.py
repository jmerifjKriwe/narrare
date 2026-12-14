"""The embedding profile service: the snapshot's gates, the stamp, the activation.

The row is a snapshot (spec §5.4): the hashed columns are immutable at the
write gate — a changed model is a new profile, because the vectors already
stored answer the old one — while name, key and base URL stay editable. The
endpoint gate lives in the kernel
(:func:`app.kernel.embeddings.provision.gate_endpoint`), one locality rule
for every saved endpoint; this service keeps the reads, the patch, the
guards and the commit — the caller-visible unit of work is always one
transaction here. The keyring write follows the provider ordering:
``save_key`` on the flushed row, ``erase_key`` when a later commit fails, so
no orphaned secret survives a failed save and no visible row points at a key
that was never written.

The stamp (A6) is one check's truth: ``POST …/{id}/test`` stores
``last_checked_at`` / ``last_check_ok`` in the same transaction as its
answer, a failure included — the last attempt overwrites. The by-value probe
stores nothing. The catalogue card's activation is the kernel's
:func:`app.kernel.embeddings.provision.provision_catalog_profile` — the rule
written once, the wizard's provisioning calls the same function — and this
service commits its outcome: the stale count in the answer is the face the
section shows, the re-embed is the user's next click. The call never starts
a job.

No side effect beyond the request's own transaction: each method commits once.
"""

from app.capabilities.settings.embedding_base import EmbeddingServiceBase
from app.capabilities.settings.embedding_errors import (
    EmbeddingProfileActiveError,
    EmbeddingProfileInUseError,
    EmbeddingProfileNotFoundError,
    EmbeddingSnapshotRefusedError,
)
from app.capabilities.settings.probing import EmbeddingProbeMixin, TestOutcome
from app.capabilities.settings.profiles import EmbeddingProfileMixin

__all__ = [
    "EmbeddingProfileActiveError",
    "EmbeddingProfileInUseError",
    "EmbeddingProfileNotFoundError",
    "EmbeddingService",
    "EmbeddingSnapshotRefusedError",
    "TestOutcome",
]


class EmbeddingService(EmbeddingProfileMixin, EmbeddingProbeMixin, EmbeddingServiceBase):
    """The embedding profile invariants over the kernel's provision helpers.

    The kernel owns the moves (:mod:`app.kernel.embeddings.provision`): the
    hash, the create, the flip. This service owns the gates and the commit —
    the caller-visible unit of work is always one transaction here.
    """
