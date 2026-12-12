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

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.contracts.knowledge import Document
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    DEFAULT_BATCH_SIZE,
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from app.kernel.embeddings.provision import (
    PROBE_TEXT,
    EmbeddingProvisionRefusedError,
    ProvisionOutcome,
    activate,
    create_profile,
    embedded_documents,
    gate_endpoint,
    provision_catalog_profile,
)
from app.kernel.errors import DomainError
from app.kernel.llm.provision import store_key
from app.kernel.secrets import (
    PROBE_KEY_STORE_REMEDY,
    NoKeyStoreError,
    can_store_key,
    erase_key,
    load_key,
    save_key,
)

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import EmbeddingProfileCreate, EmbeddingProfileUpdate
    from app.kernel.embeddings.contract import EmbeddingProvider

ENDPOINT_KIND = "openai-compatible"
"""The one kind a create or a probe may name: an onnx profile is born by
activating a catalog entry, never by the form."""

SNAPSHOT_FIELDS: tuple[str, ...] = (
    "kind",
    "model",
    "model_revision",
    "dimensions",
    "normalisation",
    "prefix_rules",
    "language_range",
    "configuration_hash",
)
"""The columns a patch may never carry: the snapshot's identity, in the
amendment's order. A change to any of them is another profile, so the write
gate refuses by name instead of silently moving a generation."""


class EmbeddingProfileNotFoundError(DomainError, LookupError):
    """No embedding profile of the user's carries the id.

    The wire sentence is the canonical ``profile not found``; the raised
    message keeps the id for the log.
    """

    status = 404

    def response_detail(self) -> str:
        return "profile not found"


class EmbeddingSnapshotRefusedError(DomainError, ValueError):
    """A hashed column in a patch body; ``field`` names it.

    The snapshot's own refusal, not a field-list one: exactly one column was
    attacked, and the answer names it alone so the row's note can quote the
    rule — a profile is a snapshot, the changed model is a new profile.
    """

    status = 422

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field

    def response_detail(self) -> dict[str, object]:
        return {"detail": str(self), "field": self.field}


class EmbeddingProfileInUseError(DomainError, RuntimeError):
    """Documents still embed with this profile; ``count`` names how many.

    ``count`` is ``None`` on the FK backstop's answer, which names no
    count the guard could not see; the payload then omits it.
    """

    status = 409

    def __init__(
        self,
        count: int | None = None,
        message: str = "the profile still embeds documents (the database refused the delete)",
    ) -> None:
        super().__init__(message)
        self.count = count

    def response_detail(self) -> dict[str, object]:
        detail: dict[str, object] = {"detail": str(self)}
        if self.count is not None:
            detail["count"] = self.count
        return detail


class EmbeddingProfileActiveError(DomainError, RuntimeError):
    """The profile is active: activate another profile before this write."""

    status = 409


@dataclass(frozen=True)
class TestOutcome:
    """One probe's facts, before the caller decides what to store."""

    ok: bool
    dimension: int | None
    latency_ms: int
    error: str | None


class EmbeddingService:
    """The embedding profile invariants over the kernel's provision helpers.

    The kernel owns the moves (:mod:`app.kernel.embeddings.provision`): the
    hash, the create, the flip. This service owns the gates and the commit —
    the caller-visible unit of work is always one transaction here.
    """

    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        """Bind profile operations to this user's session."""
        self.session = session
        self.user_id = user_id

    async def list(self) -> list[tuple[EmbeddingProfile, int]]:
        """The user's profiles, the active row first, with their document counts.

        ``embedded_documents`` is one grouped count over the user's
        documents (build fact 7), never a per-row query — and a profile no
        document embeds with answers 0, not a guessed number.
        """
        rows = (
            (
                await self.session.execute(
                    select(EmbeddingProfile)
                    .where(EmbeddingProfile.user_id == self.user_id)
                    .order_by(
                        EmbeddingProfile.is_active.desc(),
                        EmbeddingProfile.created_at,
                        EmbeddingProfile.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        counts: dict[UUID | None, int] = dict(
            (
                await self.session.execute(
                    select(Document.embedding_profile_id, func.count())
                    .where(
                        Document.user_id == self.user_id,
                        Document.embedding_profile_id.is_not(None),
                    )
                    .group_by(Document.embedding_profile_id)
                )
            ).all()
        )
        return [(profile, counts.get(profile.id, 0)) for profile in rows]

    async def create(self, payload: EmbeddingProfileCreate) -> EmbeddingProfile:
        """Store one endpoint profile; the key goes to the best tier.

        The gate vets the endpoint before anything is written; the keyring
        write runs on the flushed row so a key tier that fails there aborts
        before anything a reader could see is committed, and a commit that
        fails after the write rolls the keyring write back with
        ``erase_key`` — the provider service's ordering, unchanged.
        """
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        gate_endpoint(base_url=base_url, has_key=bool(payload.api_key))
        profile = await create_profile(
            self.session,
            self.user_id,
            {
                "name": payload.name,
                "kind": payload.kind,
                "base_url": base_url,
                "model": payload.model,
                "dimensions": payload.dimensions,
                "normalisation": "",
                "prefix_rules": "",
                "language_range": "",
                "batch_size": None,
            },
        )
        column, hint = store_key(profile.id, payload.api_key)
        if hint is not None:
            profile.api_key = column
            profile.api_key_hint = hint
        try:
            await self.session.commit()
        except Exception:
            # The keyring write already happened; roll it back so a failed
            # commit leaves no orphaned secret behind a row that never landed.
            if payload.api_key:
                with contextlib.suppress(Exception):
                    erase_key(profile.id)
            await self.session.rollback()
            raise
        return profile

    async def update(
        self, profile_id: UUID, payload: EmbeddingProfileUpdate
    ) -> tuple[EmbeddingProfile, int]:
        """Apply the patch; an absent or empty ``api_key`` keeps the stored one.

        A hashed column in the body is the snapshot's refusal, named by
        field, and so is any other field the patch does not carry — silence
        would answer 200 while changing nothing, which hides the client's
        bug. An ``onnx`` profile has no endpoint and stores no key, so a
        body that carries ``base_url`` or ``api_key`` at one is refused by
        field, the same rule in reverse: the row must never store a
        credential it can never read. The gate runs on the patched endpoint
        with the stored key taken into account, the way the provider patch
        does — redirecting a stored credential to a cleartext endpoint is
        refused here too, and the stored ``base_url`` is the normalized
        form the gate computed. ``is_active: true`` flips old-false before
        new-true and probes nothing (the stamp stays whatever the last test
        wrote); ``false`` is refused with the document count while
        documents embed here. The answer carries the row and its document
        count.
        """
        profile = await self._owned(profile_id)
        extra = payload.model_extra or {}
        for field in SNAPSHOT_FIELDS:
            if field in extra:
                raise EmbeddingSnapshotRefusedError(
                    field,
                    f"{field} is part of the profile's snapshot and cannot change;"
                    " create a new profile for another configuration",
                )
        unknown = next((field for field in extra if field not in SNAPSHOT_FIELDS), None)
        if unknown is not None:
            raise EmbeddingProvisionRefusedError(
                (unknown,),
                f"{unknown} is not a field an embedding profile's patch carries;"
                " name, base_url, api_key and is_active are the editable ones",
            )
        set_fields = payload.model_fields_set
        # An explicitly carried null or empty api_key means keep — it is not
        # a key field for the snapshot gate below (value-blind `in
        # set_fields` would refuse the keep on an onnx profile); only a
        # non-empty carried string is.
        carried = set_fields - ({"api_key"} if not payload.api_key else set())
        if profile.kind != ENDPOINT_KIND:
            keyed = [field for field in ("api_key", "base_url") if field in carried]
            if keyed:
                raise EmbeddingProvisionRefusedError(
                    tuple(keyed),
                    "an onnx profile has no endpoint and stores no key;"
                    f" {', '.join(keyed)} belongs to an endpoint profile",
                )
        if "name" in set_fields and payload.name is None:
            raise EmbeddingProvisionRefusedError(
                ("name",), "an embedding profile name cannot be cleared"
            )

        base_url = (
            (payload.base_url.rstrip("/") if payload.base_url else None)
            if "base_url" in set_fields
            else profile.base_url
        )
        if profile.kind == ENDPOINT_KIND:
            stored_a_key = bool(profile.api_key) or profile.api_key_hint is not None
            gate_endpoint(base_url=base_url, has_key=bool(payload.api_key) or stored_a_key)
        if payload.is_active is True:
            # The flip the profile row's own door offers: no probe, no stamp.
            await activate(self.session, self.user_id, profile)
        elif payload.is_active is False:
            count = await self._document_count(profile.id)
            if count:
                raise EmbeddingProfileInUseError(
                    count,
                    f"{count} documents still embed with this profile;"
                    " point them at another profile before deactivating it",
                )
            profile.is_active = False

        prior_column = profile.api_key
        prior_plaintext: str | None = None
        if prior_column:
            with contextlib.suppress(Exception):
                prior_plaintext = load_key(profile.id, prior_column)
        elif profile.api_key_hint is not None:
            # The keychain tier: the column is empty and the credential
            # lives in the keychain entry the save below is about to
            # overwrite. Capture it now — after the overwrite, the
            # failed-commit restore could not put it back, and a failed
            # commit must not leave the profile keyless.
            with contextlib.suppress(Exception):
                prior_plaintext = load_key(profile.id, "")
        if "name" in set_fields and payload.name is not None:
            profile.name = payload.name
        if "base_url" in set_fields:
            # The normalized spelling, never the payload's raw one.
            profile.base_url = base_url
        await self.session.flush()
        if payload.api_key:
            column, hint = store_key(profile.id, payload.api_key)
            profile.api_key = column
            profile.api_key_hint = hint
        try:
            await self.session.commit()
        except Exception:
            # A new key was already written to the keyring; roll it back and
            # restore the prior credential so a failed commit does not leave
            # the profile keyless. The ciphertext tier needs no restore — its
            # credential sits in the row, which the failed commit never
            # changed — but the keychain entry the save overwrote is put
            # back from the captured plaintext, whichever tier held it.
            if payload.api_key:
                with contextlib.suppress(Exception):
                    erase_key(profile.id)
                if prior_plaintext is not None:
                    with contextlib.suppress(Exception):
                        save_key(profile.id, prior_plaintext)
            await self.session.rollback()
            raise
        return profile, await self._document_count(profile.id)

    async def delete(self, profile_id: UUID) -> None:
        """Remove a profile no document embeds with and that is not active.

        The active row is refused first — deactivation is the user's own
        move — then the document count: a generation deletion would erase.
        The flush is the refusal point before the keychain is touched: the
        database's RESTRICT is the atomic backstop behind the count, and a
        key-store failure at the erase still prevents the delete.
        """
        profile = await self._owned(profile_id)
        if profile.is_active:
            raise EmbeddingProfileActiveError(
                "the profile is active; activate another profile before deleting it"
            )
        count = await self._document_count(profile.id)
        if count:
            raise EmbeddingProfileInUseError(
                count,
                f"{count} documents still embed with this profile;"
                " point them at another profile before deleting it",
            )
        await self.session.delete(profile)
        try:
            await self.session.flush()
        except IntegrityError:
            await self.session.rollback()
            raise EmbeddingProfileInUseError(count=None) from None
        try:
            erase_key(profile.id)
        except NoKeyStoreError:
            raise
        except Exception as failure:
            raise NoKeyStoreError(f"the key store failed while erasing: {failure}") from failure
        await self.session.commit()

    async def test(self, profile_id: UUID) -> TestOutcome:
        """One short probe through the profile's own configuration, stamped.

        The outcome is data, not a status: a dead endpoint, a refused key, a
        missing model file or a lost keychain is a failed test that names why.
        The stamp always rides the answer's transaction — a failure
        overwrites an older success (A6), because the stamp is one check's
        truth, not a health claim.
        """
        profile = await self._owned(profile_id)
        outcome = await self._probe_profile(profile)
        profile.last_checked_at = datetime.now(UTC)
        profile.last_check_ok = outcome.ok
        await self.session.commit()
        return outcome

    async def probe(self, payload: EmbeddingProfileCreate) -> TestOutcome:
        """The form's probe: by value, stores nothing.

        The gate vets the configuration first — a probe that could never
        answer is a refusal naming the field — then the key store stands
        guard with its remedy (the same sentence every probe door names),
        and one short text goes to the endpoint the form names. No row, no
        stamp, no keyring write: the key travels in the request only.
        """
        started = monotonic()
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        gate_endpoint(base_url=base_url, has_key=bool(payload.api_key))
        assert base_url is not None  # the gate refuses the absence above
        if payload.api_key and not can_store_key():
            # §5.6: a probe that carries a key checks the store first and
            # reports its absence as the probe problem — not as a 503 the
            # user meets later at provisioning.
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=PROBE_KEY_STORE_REMEDY,
            )
        provider = OpenAICompatibleEmbeddingProvider(
            OpenAIEmbeddingSettings(
                base_url=base_url,
                model=payload.model,
                api_key=payload.api_key,
                dimensions=payload.dimensions,
                batch_size=DEFAULT_BATCH_SIZE,
            )
        )
        started = monotonic()
        try:
            vectors = await provider.embed([PROBE_TEXT])
        except Exception as failure:
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=str(failure),
            )
        return TestOutcome(
            ok=True,
            dimension=len(vectors[0]) if vectors else None,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )

    async def activate_entry(self, entry_id: str, name: str | None) -> ProvisionOutcome:
        """The card's one-click activation: the kernel's rule, this commit.

        :func:`app.kernel.embeddings.provision.provision_catalog_profile`
        owns the rule — the refusals in A3's order before anything loads,
        the probe *before* every write, create-or-reuse by hash, the
        acceptance copy, the stamp, the flip old-false before new-true —
        and this service owns the transaction: one commit, whatever the
        outcome wrote. The wizard's provisioning calls the kernel function
        directly, so a bypassed client cannot mint a stamped profile
        either. The call never starts a job.
        """
        outcome = await provision_catalog_profile(self.session, self.user_id, entry_id, name=name)
        await self.session.commit()
        return outcome

    async def _probe_profile(self, profile: EmbeddingProfile) -> TestOutcome:
        """One short probe through a stored row's configuration, unstamped.

        An ``onnx`` row runs its pin-checked entry, an endpoint row its
        endpoint; a stored ``fake`` — or any kind no adapter knows — serves
        nothing and says so, the same refusal resolution answers with. The
        adapter's *construction* belongs inside the try as much as the call:
        an onnx row whose entry left the catalog or whose pin moved refuses
        in ``from_profile``, and an endpoint row whose key its tier can no
        longer produce refuses in the key read — both are failed checks the
        answer carries as data, never a 500, so the stamp can honestly
        record them (A6).
        """
        started = monotonic()
        if profile.kind not in ("onnx", ENDPOINT_KIND):
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=(
                    f"a profile of kind {profile.kind!r} serves nothing;"
                    " create an endpoint profile or activate a catalog entry"
                ),
            )
        try:
            provider: EmbeddingProvider
            if profile.kind == "onnx":
                provider = OnnxEmbeddingProvider.from_profile(profile)
            else:
                provider = OpenAICompatibleEmbeddingProvider.from_profile(profile)
            vectors = await provider.embed([PROBE_TEXT])
        except Exception as failure:
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=str(failure),
            )
        return TestOutcome(
            ok=True,
            dimension=len(vectors[0]) if vectors else None,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )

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
